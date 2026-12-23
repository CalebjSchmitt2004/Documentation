#!/usr/bin/env python3
"""Vault maintenance CLI.

    python manage.py stats                 # what is in the vault
    python manage.py reindex               # rebuild data/index.json
    python manage.py backup [-o FILE]      # tar.gz the whole vault
    python manage.py restore ARCHIVE [-y]  # restore a backup (asks first)
    python manage.py verify                # check every file is readable
    python manage.py prune-trash [--days N]
    python manage.py export-org ORG_ID [-o FILE]

Everything talks to ``app.storage.Store``, so a backup is just the files.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.storage import ORG_COLLECTIONS, Store, read_json
from app.utils import human_size, iso, utcnow


def data_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path(os.environ.get("DOCS_DATA_DIR", ROOT / "data")).resolve()


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------
def cmd_stats(store: Store) -> int:
    orgs = store.list_orgs()
    print(f"data dir : {store.root}")
    print(f"size     : {human_size(dir_size(store.root))}")
    print(f"orgs     : {len(orgs)}")
    totals: dict[str, int] = {}
    for org in orgs:
        print(f"  - {org.get('name')} ({org['id']})")
        for coll in ORG_COLLECTIONS:
            n = len(store.list_records(org["id"], coll))
            totals[coll] = totals.get(coll, 0) + n
    print("records:")
    for coll in ORG_COLLECTIONS:
        count = totals.get(coll, 0)
        suffix = ""
        if coll == "documents":
            bodies = sum(
                1 for org in orgs for _ in store.coll_dir(org["id"], "documents").glob("*.md")
            )
            suffix = f"  ({bodies} .md bodies)"
        if coll == "attachments":
            files = sum(
                1
                for org in orgs
                for _ in (store.coll_dir(org["id"], "attachments") / "files").glob("*")
            )
            suffix = f"  ({files} files on disk)"
        print(f"  {coll:<18} {count:>5}{suffix}")
    print(f"flexible asset types: {len(store.list_fatypes())}")
    print(f"activity events     : {len(store.activity(limit=100000))}")
    return 0


def cmd_reindex(store: Store) -> int:
    payload = store.build_index()
    print(f"indexed {payload['count']} records across {payload['organizations']} organizations")
    print(f"written to {store.root / 'index.json'}")
    return 0


def cmd_backup(store: Store, out: str | None) -> int:
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    target = Path(out).expanduser() if out else ROOT / f"backup-{stamp}.tar.gz"
    with tarfile.open(target, "w:gz") as tar:
        tar.add(store.root, arcname="data")
    print(f"backup written to {target} ({human_size(target.stat().st_size)})")
    print("restore with: python manage.py restore " + str(target))
    return 0


def cmd_restore(store: Store, archive: str, assume_yes: bool) -> int:
    src = Path(archive).expanduser().resolve()
    if not src.exists():
        print(f"archive not found: {src}")
        return 1
    if not assume_yes:
        answer = input(f"Replace ALL data in {store.root} from {src}? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            print("aborted")
            return 1
    staging = Path(tempfile.mkdtemp(prefix="itglue-restore-"))
    with tarfile.open(src, "r:gz") as tar:
        tar.extractall(staging, filter="data")
    extracted = staging / "data"
    if not extracted.exists():
        print("archive does not contain a data/ directory")
        return 1

    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    if store.root.exists():
        safety = store.root.with_name(f"data-before-restore-{stamp}")
        shutil.move(str(store.root), str(safety))
        print(f"previous data kept at {safety}")
    shutil.copytree(extracted, store.root)
    shutil.rmtree(staging, ignore_errors=True)
    store.bootstrap()
    payload = store.build_index()
    print(f"restored {payload['count']} records — index rebuilt")
    return 0


def cmd_verify(store: Store) -> int:
    problems: list[str] = []
    checked = 0
    for org in store.list_orgs():
        org_id = org["id"]
        for coll in ORG_COLLECTIONS:
            for path in store.coll_dir(org_id, coll).glob("*.json"):
                checked += 1
                data = read_json(path)
                if not isinstance(data, dict):
                    problems.append(f"unreadable JSON: {path}")
                    continue
                if "id" not in data:
                    problems.append(f"missing id: {path}")
            if coll == "documents":
                for path in store.coll_dir(org_id, "documents").glob("*.md"):
                    checked += 1
                    try:
                        path.read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError) as exc:
                        problems.append(f"unreadable markdown: {path} ({exc})")
            if coll == "attachments":
                for rec in store.list_records(org_id, "attachments"):
                    checked += 1
                    if not store.attachment_file_path(org_id, rec):
                        problems.append(
                            f"missing bytes for attachment {org_id}/{rec['id']} "
                            f"({rec.get('filename')})"
                        )
    print(f"checked {checked} files")
    if problems:
        print(f"{len(problems)} problem(s):")
        for p in problems[:50]:
            print("  " + p)
        return 1
    print("everything readable — no missing files")
    return 0


def cmd_prune_trash(store: Store, days: int | None) -> int:
    trash = store.root / "trash"
    if not trash.exists():
        print("trash is empty")
        return 0
    entries = sorted(p for p in trash.iterdir() if p.is_dir())
    if days is None:
        print(f"{len(entries)} item(s) in trash: {trash}")
        for p in entries:
            print("  " + p.name)
        print("re-run with --days N to delete items older than N days")
        return 0

    cutoff = utcnow().timestamp() - days * 86400
    removed = 0
    for p in entries:
        if p.stat().st_mtime < cutoff:
            shutil.rmtree(p, ignore_errors=True)
            removed += 1
    print(f"removed {removed} trash item(s) older than {days} days")
    return 0


def cmd_export_org(store: Store, org_id: str, out: str | None) -> int:
    try:
        org = store.get_org(org_id)
    except Exception:
        print(f"organization not found: {org_id}")
        return 1
    bundle = {"organization": org, "exported_at": iso(), "collections": {}}
    for coll in ORG_COLLECTIONS:
        recs = store.list_records(org_id, coll)
        if coll == "documents":
            for rec in recs:
                rec["body_markdown"] = store.read_doc_body(org_id, rec["id"])
        bundle["collections"][coll] = recs
    target = Path(out).expanduser() if out else ROOT / f"{org_id}-export.json"
    target.write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    print(f"exported {org.get('name')} to {target} ({human_size(target.stat().st_size)})")
    return 0


def dir_size(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            with contextlib.suppress(OSError):
                total += p.stat().st_size
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description="Documentation vault maintenance")
    ap.add_argument("--data", help="data directory (default $DOCS_DATA_DIR or ./data)")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("stats")
    sub.add_parser("reindex")
    sub.add_parser("verify")

    b = sub.add_parser("backup")
    b.add_argument("-o", "--output")

    r = sub.add_parser("restore")
    r.add_argument("archive")
    r.add_argument("-y", "--yes", action="store_true")

    t = sub.add_parser("prune-trash")
    t.add_argument("--days", type=int)

    e = sub.add_parser("export-org")
    e.add_argument("org_id")
    e.add_argument("-o", "--output")

    args = ap.parse_args()
    store = Store(data_dir(args.data))
    store.bootstrap()

    if args.command == "stats":
        return cmd_stats(store)
    if args.command == "reindex":
        return cmd_reindex(store)
    if args.command == "backup":
        return cmd_backup(store, args.output)
    if args.command == "restore":
        return cmd_restore(store, args.archive, args.yes)
    if args.command == "verify":
        return cmd_verify(store)
    if args.command == "prune-trash":
        return cmd_prune_trash(store, args.days)
    if args.command == "export-org":
        return cmd_export_org(store, args.org_id, args.output)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
