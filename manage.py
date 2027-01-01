#!/usr/bin/env python3
"""Maintenance commands for a Documentation vault.

Everything here works directly on the data directory, so it runs without the web
app — useful from cron, from a backup script, or from a shell on a box that is not
serving at the moment.

    python manage.py stats
    python manage.py verify
    python manage.py reindex
    python manage.py backup -o vault.tar.gz
    python manage.py restore vault.tar.gz
    python manage.py prune-trash --days 30
    python manage.py export-org northwind-traders -o northwind.json

The data directory is ``DOCS_DATA_DIR`` if set, otherwise ``./data``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tarfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import Config  # noqa: E402
from app.storage import (  # noqa: E402
    ORG_COLLECTIONS,
    Store,
    _is_sidecar,
    read_json,
)
from app.utils import human_size, utcnow  # noqa: E402


def open_store(args) -> Store:
    root = Path(args.data or Config.DATA_DIR).resolve()
    if not root.exists():
        sys.exit(f"No data directory at {root}. Nothing to do.")
    store = Store(root)
    store.bootstrap()
    return store


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------
def cmd_stats(args) -> int:
    store = open_store(args)
    orgs = store.list_orgs()

    print(f"Data directory {store.root}")
    print(f"Organizations  {len(orgs)}\n")

    total_bytes = 0
    for path in store.root.rglob("*"):
        if path.is_file():
            total_bytes += path.stat().st_size

    header = f"{'':26s}" + "".join(f"{o.get('name', o['id'])[:12]:>14s}" for o in orgs)
    print(header)
    for collection in ORG_COLLECTIONS:
        counts = [len(store.list_records(org["id"], collection)) for org in orgs]
        if not any(counts):
            continue
        row = f"  {collection:24s}" + "".join(f"{n:>14d}" for n in counts)
        print(row)

    print()
    print(f"  {'index entries':24s}{store.index(force=True)['count']:>14d}")
    print(f"  {'activity events':24s}{len(store.activity(limit=10**9)):>14d}")
    print(f"  {'flexible asset types':24s}{len(store.list_fatypes()):>14d}")
    print(f"\nDisk used      {human_size(total_bytes)}")

    bodies = sum(
        len(store.read_doc_body(org["id"], doc["id"]))
        for org in orgs
        for doc in store.list_records(org["id"], "documents")
    )
    files = sum(len(store.list_records(org["id"], "attachments")) for org in orgs)
    print(f"Document text  {bodies:,} chars")
    print(f"Stored files   {files}")
    return 0


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
def cmd_verify(args) -> int:
    store = open_store(args)
    problems: list[str] = []
    checked = 0

    for org in store.list_orgs():
        org_id = org["id"]
        for collection in ORG_COLLECTIONS:
            folder = store.coll_dir(org_id, collection)
            if not folder.exists():
                continue
            for path in folder.glob("*.json"):
                # Rack device/link and IPAM host files sit beside the records they
                # belong to but are not records themselves.
                if _is_sidecar(path.name):
                    continue
                checked += 1
                data = read_json(path)
                if not isinstance(data, dict):
                    problems.append(f"{org_id}/{collection}/{path.name}: not a JSON object")
                    continue
                if data.get("id") != path.stem:
                    problems.append(
                        f"{org_id}/{collection}/{path.name}: id is {data.get('id')!r}"
                    )
                if collection == "documents":
                    body = folder / f"{path.stem}.md"
                    if not body.exists():
                        problems.append(f"{org_id}/documents/{path.stem}: no .md body")
                if collection == "attachments":
                    if not store.attachment_file_path(org_id, data):
                        problems.append(
                            f"{org_id}/attachments/{path.stem}: payload missing on disk"
                        )
        for doc in store.list_records(org_id, "documents"):
            if not store.record_path(org_id, "documents", doc["id"]).exists():
                problems.append(f"{org_id}/documents/{doc['id']}: body without metadata")

    print(f"Checked {checked} record files across {len(store.list_orgs())} organization(s).")
    if problems:
        print(f"\n{len(problems)} problem(s):", file=sys.stderr)
        for problem in problems[:40]:
            print(f"  {problem}", file=sys.stderr)
        if len(problems) > 40:
            print(f"  … and {len(problems) - 40} more", file=sys.stderr)
        return 1
    print("Everything readable and internally consistent.")
    return 0


# ---------------------------------------------------------------------------
# reindex
# ---------------------------------------------------------------------------
def cmd_reindex(args) -> int:
    store = open_store(args)
    index = store.build_index()
    print(f"Indexed {index['count']} entries across {index['organizations']} organization(s).")
    return 0


# ---------------------------------------------------------------------------
# backup / restore
# ---------------------------------------------------------------------------
def cmd_backup(args) -> int:
    store = open_store(args)
    target = Path(args.output).resolve()
    if target.exists() and not args.force:
        sys.exit(f"{target} exists. Pass --force to overwrite.")

    with tarfile.open(target, "w:gz") as archive:
        archive.add(store.root, arcname="data")
    size = human_size(target.stat().st_size)
    print(f"Wrote {target} ({size})")
    return 0


def cmd_restore(args) -> int:
    source = Path(args.archive).resolve()
    if not source.exists():
        sys.exit(f"No such archive: {source}")
    root = Path(args.data or Config.DATA_DIR).resolve()

    # Never destroy what is there: move it aside with a timestamp so a bad
    # restore is one `mv` away from being undone.
    if root.exists() and any(root.iterdir()):
        aside = root.with_name(f"{root.name}.before-restore-{utcnow().strftime('%Y%m%d%H%M%S')}")
        shutil.move(str(root), str(aside))
        print(f"Existing data moved aside to {aside}")
    root.mkdir(parents=True, exist_ok=True)

    # Archives made by `backup` wrap everything in a top-level ``data/``. Extract
    # to a staging directory, then move whichever layout we actually got into
    # place — so restoring into /srv/vault does not produce /srv/vault/data/data.
    staging = root.parent / f".restore-{utcnow().strftime('%Y%m%d%H%M%S')}"
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(source, "r:gz") as archive:
            for member in archive.getmembers():
                # refuse absolute paths and traversal out of the extraction root
                if member.name.startswith("/") or ".." in Path(member.name).parts:
                    sys.exit(f"Refusing to extract unsafe path: {member.name}")
            archive.extractall(path=staging, filter="data")

        inner = staging / "data"
        payload = inner if inner.is_dir() else staging
        for child in payload.iterdir():
            destination = root / child.name
            if destination.exists():
                if destination.is_dir():
                    shutil.rmtree(destination)
                else:
                    destination.unlink()
            shutil.move(str(child), str(destination))
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    orgs = len(Store(root).list_orgs())
    print(f"Restored into {root} ({orgs} organization(s))")
    return 0


# ---------------------------------------------------------------------------
# prune-trash
# ---------------------------------------------------------------------------
def cmd_prune_trash(args) -> int:
    store = open_store(args)
    trash = store.root / "trash"
    if not trash.exists():
        print("No trash directory.")
        return 0

    cutoff = utcnow() - timedelta(days=args.days)
    removed = 0
    kept = 0
    for entry in sorted(trash.iterdir()):
        if not entry.is_dir():
            continue
        # trash folders are named <stamp>-<collection>-<id>; the stamp is the
        # deletion time, so an unparseable name is left alone rather than guessed
        stamp = entry.name.split("-", 1)[0]
        try:
            when = utcnow().strptime(stamp, "%Y%m%d%H%M%S")
        except ValueError:
            kept += 1
            continue
        if when.replace(tzinfo=cutoff.tzinfo) < cutoff:
            shutil.rmtree(entry)
            removed += 1
        else:
            kept += 1

    print(f"Removed {removed} trash item(s) older than {args.days} days; kept {kept}.")
    return 0


# ---------------------------------------------------------------------------
# export-org
# ---------------------------------------------------------------------------
def cmd_export_org(args) -> int:
    store = open_store(args)
    try:
        org = store.get_org(args.org_id)
    except Exception:
        sys.exit(f"No such organization: {args.org_id}")

    payload: dict = {"organization": org, "collections": {}}
    for collection in ORG_COLLECTIONS:
        records = store.list_records(org["id"], collection)
        if collection == "documents":
            for record in records:
                record["_body"] = store.read_doc_body(org["id"], record["id"])
        payload["collections"][collection] = records

    target = Path(args.output)
    if target.suffix == ".json":
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", "utf-8")
    else:
        target.write_bytes(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))

    total = sum(len(v) for v in payload["collections"].values())
    print(f"Exported {org.get('name') or org['id']}: {total} records to {target}")
    return 0


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Maintenance commands for a Documentation vault")
    parser.add_argument("--data", default=None, help="data directory (default DOCS_DATA_DIR or ./data)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("stats", help="counts, disk use and tallies").set_defaults(func=cmd_stats)
    sub.add_parser("verify", help="check every JSON, Markdown and file is readable").set_defaults(
        func=cmd_verify
    )
    sub.add_parser("reindex", help="regenerate data/index.json").set_defaults(func=cmd_reindex)

    backup = sub.add_parser("backup", help="archive the data directory")
    backup.add_argument("-o", "--output", default="documentation-backup.tar.gz")
    backup.add_argument("-f", "--force", action="store_true")
    backup.set_defaults(func=cmd_backup)

    restore = sub.add_parser("restore", help="restore from an archive")
    restore.add_argument("archive")
    restore.set_defaults(func=cmd_restore)

    prune = sub.add_parser("prune-trash", help="delete trash older than N days")
    prune.add_argument("--days", type=int, default=30)
    prune.set_defaults(func=cmd_prune_trash)

    export = sub.add_parser("export-org", help="one organization as JSON")
    export.add_argument("org_id")
    export.add_argument("-o", "--output", default="organization.json")
    export.set_defaults(func=cmd_export_org)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
