"""Filesystem storage engine.

Design goals
------------
* Every record is a plain ``.json`` file with human-readable keys.
* Every document body is a real ``.md`` file next to its metadata.
* Every uploaded file is stored as its **exact original bytes**.
* Nothing is hidden in a database, so an AI agent (or a human with ``grep``)
  can read the entire vault straight off disk.

Layout
------
::

    data/
      index.json                     global search/list index (rebuildable)
      activity.jsonl                 append-only audit log
      flexible_asset_types/<id>.json global flexible asset type definitions
      organizations/<org-id>/
        organization.json
        configurations/<id>.json
        contacts/<id>.json
        locations/<id>.json
        passwords/<id>.json
        domains/<id>.json
        ssl_certificates/<id>.json
        flexible_assets/<id>.json
        documents/<id>.json + documents/<id>.md
        attachments/<id>.json + attachments/files/<id>__<original-name>
        revisions/<collection>/<id>/<timestamp>.json
      trash/<timestamp>-<collection>-<id>/...
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import threading
from pathlib import Path
from typing import Any

from .utils import iso, safe_filename, slugify, utcnow

# Collections that live inside an organization folder.
ORG_COLLECTIONS = (
    "configurations",
    "contacts",
    "locations",
    "passwords",
    "domains",
    "ssl_certificates",
    "flexible_assets",
    "documents",
    "attachments",
    "networks",
    "racks",
    "vendors",
    "websites",
    "checklists",
)

COLLECTION_PREFIX = {
    "organizations": "org",
    "configurations": "cfg",
    "contacts": "con",
    "locations": "loc",
    "passwords": "pwd",
    "domains": "dom",
    "ssl_certificates": "ssl",
    "flexible_assets": "fa",
    "flexible_asset_types": "fat",
    "documents": "doc",
    "attachments": "att",
    "networks": "net",
    "racks": "rck",
    "vendors": "ven",
    "websites": "web",
    "checklists": "chk",
}


class StorageError(Exception):
    pass


class NotFound(StorageError):
    pass


#: Suffixes that mark a JSON file as a companion to a record rather than a
#: record. Checked by ``list_records`` so a rack's device/link files never show
#: up as phantom racks.
SIDECAR_SUFFIXES = (".devices.json", ".links.json", ".hosts.json", ".layout.json")


def _is_sidecar(filename: str) -> bool:
    return any(filename.endswith(suffix) for suffix in SIDECAR_SUFFIXES)


def new_id(collection: str) -> str:
    prefix = COLLECTION_PREFIX.get(collection, "rec")
    return f"{prefix}_{utcnow().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def write_json(path: Path, payload: Any) -> None:
    _atomic_write(path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, UnicodeDecodeError):
        return default


class Store:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir)
        self._lock = threading.RLock()
        self._index_cache: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # paths
    # ------------------------------------------------------------------
    @property
    def org_root(self) -> Path:
        return self.root / "organizations"

    def org_dir(self, org_id: str) -> Path:
        return self.org_root / org_id

    def coll_dir(self, org_id: str, collection: str) -> Path:
        return self.org_dir(org_id) / collection

    def record_path(self, org_id: str, collection: str, rec_id: str) -> Path:
        return self.coll_dir(org_id, collection) / f"{rec_id}.json"

    # ------------------------------------------------------------------
    # bootstrap
    # ------------------------------------------------------------------
    def bootstrap(self) -> None:
        with self._lock:
            for sub in ("organizations", "flexible_asset_types", "trash"):
                (self.root / sub).mkdir(parents=True, exist_ok=True)
            if not (self.root / "activity.jsonl").exists():
                _atomic_write(self.root / "activity.jsonl", b"")

    # ------------------------------------------------------------------
    # organizations
    # ------------------------------------------------------------------
    def org_exists(self, org_id: str) -> bool:
        return (self.org_dir(org_id) / "organization.json").exists()

    def unique_org_id(self, name: str) -> str:
        base = slugify(name, "organization")
        candidate, n = base, 2
        while self.org_exists(candidate):
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    def list_orgs(self) -> list[dict]:
        out = []
        if not self.org_root.exists():
            return out
        for child in sorted(self.org_root.iterdir()):
            if not child.is_dir():
                continue
            meta = read_json(child / "organization.json")
            if meta:
                meta.setdefault("id", child.name)
                out.append(meta)
        out.sort(key=lambda o: str(o.get("name", "")).lower())
        return out

    def get_org(self, org_id: str) -> dict:
        meta = read_json(self.org_dir(org_id) / "organization.json")
        if not meta:
            raise NotFound(f"Organization {org_id} not found")
        meta.setdefault("id", org_id)
        return meta

    def save_org(self, meta: dict) -> dict:
        org_id = meta["id"]
        path = self.org_dir(org_id) / "organization.json"
        write_json(path, meta)
        for sub in ORG_COLLECTIONS:
            (self.org_dir(org_id) / sub).mkdir(parents=True, exist_ok=True)
        (self.org_dir(org_id) / "attachments" / "files").mkdir(parents=True, exist_ok=True)
        (self.org_dir(org_id) / "revisions").mkdir(parents=True, exist_ok=True)
        return meta

    def delete_org(self, org_id: str, actor: str = "system") -> None:
        src = self.org_dir(org_id)
        if not src.exists():
            raise NotFound(f"Organization {org_id} not found")
        dest = self.root / "trash" / f"{utcnow().strftime('%Y%m%d%H%M%S')}-organization-{org_id}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        self.invalidate()

    # ------------------------------------------------------------------
    # generic records
    # ------------------------------------------------------------------
    def list_records(self, org_id: str, collection: str) -> list[dict]:
        folder = self.coll_dir(org_id, collection)
        out: list[dict] = []
        if not folder.exists():
            return out
        for path in folder.glob("*.json"):
            # Sidecar documents share the folder with the records they belong
            # to (`<id>.devices.json`, `<id>.hosts.json`, `<id>.links.json`) and
            # must never be mistaken for a record of their own.
            if _is_sidecar(path.name):
                continue
            data = read_json(path)
            if isinstance(data, dict):
                data.setdefault("id", path.stem)
                data.setdefault("organization_id", org_id)
                data["_collection"] = collection
                out.append(data)
        out.sort(key=lambda r: (str(r.get("name") or r.get("title") or "").lower(), r["id"]))
        return out

    def get_record(self, org_id: str, collection: str, rec_id: str) -> dict:
        data = read_json(self.record_path(org_id, collection, rec_id))
        if not isinstance(data, dict):
            raise NotFound(f"{collection}/{rec_id} not found")
        data.setdefault("id", rec_id)
        data.setdefault("organization_id", org_id)
        data["_collection"] = collection
        return data

    def create_record(
        self, org_id: str, collection: str, data: dict, actor: str = "system"
    ) -> dict:
        if collection not in ORG_COLLECTIONS:
            raise StorageError(f"Unknown collection {collection}")
        if not self.org_exists(org_id):
            raise NotFound(f"Organization {org_id} not found")
        with self._lock:
            rec_id = data.get("id") or new_id(collection)
            now = iso()
            record = {
                "id": rec_id,
                "organization_id": org_id,
                "created_at": now,
                "updated_at": now,
                "created_by": actor,
                "updated_by": actor,
                "revision": 1,
                "archived": False,
                "tags": [],
            }
            record.update({k: v for k, v in data.items() if k != "_collection"})
            record["id"] = rec_id
            record["organization_id"] = org_id
            write_json(self.record_path(org_id, collection, rec_id), self._clean(record))
            self.log_activity(
                actor,
                "create",
                collection,
                rec_id,
                org_id,
                record.get("name") or record.get("title") or "",
            )
            self.invalidate()
            return record

    def update_record(
        self, org_id: str, collection: str, rec_id: str, patch: dict, actor: str = "system"
    ) -> dict:
        with self._lock:
            current = self.get_record(org_id, collection, rec_id)
            self._snapshot(org_id, collection, rec_id, current)
            clean_current = self._clean(current)
            updated = {**clean_current, **{k: v for k, v in patch.items() if k != "_collection"}}
            updated["id"] = rec_id
            updated["organization_id"] = org_id
            updated["created_at"] = current.get("created_at")
            updated["created_by"] = current.get("created_by")
            updated["revision"] = int(current.get("revision") or 1) + 1
            updated["updated_at"] = iso()
            updated["updated_by"] = actor
            write_json(self.record_path(org_id, collection, rec_id), self._clean(updated))
            self.log_activity(
                actor,
                "update",
                collection,
                rec_id,
                org_id,
                updated.get("name") or updated.get("title") or "",
            )
            self.invalidate()
            return updated

    def delete_record(
        self, org_id: str, collection: str, rec_id: str, actor: str = "system", hard: bool = False
    ) -> None:
        with self._lock:
            record = self.get_record(org_id, collection, rec_id)
            label = record.get("name") or record.get("title") or ""
            if hard:
                self.record_path(org_id, collection, rec_id).unlink(missing_ok=True)
                if collection == "documents":
                    (self.coll_dir(org_id, "documents") / f"{rec_id}.md").unlink(missing_ok=True)
            else:
                stamp = utcnow().strftime("%Y%m%d%H%M%S")
                dest = self.root / "trash" / f"{stamp}-{collection}-{rec_id}"
                dest.mkdir(parents=True, exist_ok=True)
                write_json(dest / f"{rec_id}.json", record)
                if collection == "documents":
                    body = self.coll_dir(org_id, "documents") / f"{rec_id}.md"
                    if body.exists():
                        shutil.copy2(body, dest / f"{rec_id}.md")
                    body.unlink(missing_ok=True)
                if collection == "attachments":
                    for f in (self.coll_dir(org_id, "attachments") / "files").glob(f"{rec_id}__*"):
                        shutil.move(str(f), str(dest / f.name))
                self.record_path(org_id, collection, rec_id).unlink(missing_ok=True)
            self.log_activity(actor, "delete", collection, rec_id, org_id, label)
            self.invalidate()

    # ------------------------------------------------------------------
    # documents (JSON metadata + real .md body)
    # ------------------------------------------------------------------
    def doc_body_path(self, org_id: str, doc_id: str) -> Path:
        return self.coll_dir(org_id, "documents") / f"{doc_id}.md"

    def read_doc_body(self, org_id: str, doc_id: str) -> str:
        path = self.doc_body_path(org_id, doc_id)
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def write_doc_body(self, org_id: str, doc_id: str, body: str) -> None:
        _atomic_write(self.doc_body_path(org_id, doc_id), body.encode("utf-8"))

    # ------------------------------------------------------------------
    # attachments (JSON metadata + exact original bytes)
    # ------------------------------------------------------------------
    def attachment_file_path(self, org_id: str, att: dict) -> Path | None:
        name = (
            att.get("stored_name") or f"{att['id']}__{safe_filename(att.get('filename', 'file'))}"
        )
        path = self.coll_dir(org_id, "attachments") / "files" / name
        return path if path.exists() else None

    def store_attachment_bytes(self, org_id: str, att_id: str, filename: str, data: bytes) -> str:
        files_dir = self.coll_dir(org_id, "attachments") / "files"
        files_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{att_id}__{safe_filename(filename)}"
        _atomic_write(files_dir / stored_name, data)
        return stored_name

    # ------------------------------------------------------------------
    # revisions
    # ------------------------------------------------------------------
    def _snapshot(self, org_id: str, collection: str, rec_id: str, record: dict) -> None:
        rev_dir = self.org_dir(org_id) / "revisions" / collection / rec_id
        rev_dir.mkdir(parents=True, exist_ok=True)
        stamp = utcnow().strftime("%Y%m%d%H%M%S%f")
        write_json(rev_dir / f"{stamp}.json", self._clean(record))
        if collection == "documents":
            body = self.read_doc_body(org_id, rec_id)
            if body:
                _atomic_write(rev_dir / f"{stamp}.md", body.encode("utf-8"))

    def list_revisions(self, org_id: str, collection: str, rec_id: str) -> list[dict]:
        rev_dir = self.org_dir(org_id) / "revisions" / collection / rec_id
        if not rev_dir.exists():
            return []
        out = []
        for path in sorted(rev_dir.glob("*.json"), reverse=True):
            data = read_json(path, {}) or {}
            out.append(
                {
                    "stamp": path.stem,
                    "when": data.get("updated_at") or "",
                    "by": data.get("updated_by") or "",
                    "revision": data.get("revision"),
                    "title": data.get("name") or data.get("title") or "",
                    "file": str(path.relative_to(self.root)),
                    "size": path.stat().st_size,
                }
            )
        return out

    def read_revision(self, org_id: str, collection: str, rec_id: str, stamp: str) -> dict:
        rev_dir = self.org_dir(org_id) / "revisions" / collection / rec_id
        data = read_json(rev_dir / f"{stamp}.json")
        if not data:
            raise NotFound("Revision not found")
        body_path = rev_dir / f"{stamp}.md"
        data["_body"] = body_path.read_text(encoding="utf-8") if body_path.exists() else ""
        return data

    # ------------------------------------------------------------------
    # global flexible asset types
    # ------------------------------------------------------------------
    def list_fatypes(self) -> list[dict]:
        folder = self.root / "flexible_asset_types"
        out = []
        for path in sorted(folder.glob("*.json")):
            data = read_json(path)
            if isinstance(data, dict):
                data.setdefault("id", path.stem)
                out.append(data)
        out.sort(key=lambda t: str(t.get("name", "")).lower())
        return out

    def get_fatype(self, type_id: str) -> dict:
        data = read_json(self.root / "flexible_asset_types" / f"{type_id}.json")
        if not isinstance(data, dict):
            raise NotFound("Flexible asset type not found")
        data.setdefault("id", type_id)
        return data

    def save_fatype(self, data: dict) -> dict:
        type_id = data.get("id") or new_id("flexible_asset_types")
        data["id"] = type_id
        data["updated_at"] = iso()
        data.setdefault("created_at", data["updated_at"])
        write_json(self.root / "flexible_asset_types" / f"{type_id}.json", data)
        self.invalidate()
        return data

    def delete_fatype(self, type_id: str) -> None:
        (self.root / "flexible_asset_types" / f"{type_id}.json").unlink(missing_ok=True)
        self.invalidate()

    # ------------------------------------------------------------------
    # activity log
    # ------------------------------------------------------------------
    def log_activity(
        self,
        actor: str,
        action: str,
        collection: str,
        rec_id: str,
        org_id: str | None,
        label: str = "",
        extra: dict | None = None,
    ) -> None:
        entry = {
            "at": iso(),
            "actor": actor or "system",
            "action": action,
            "collection": collection,
            "record_id": rec_id,
            "organization_id": org_id,
            "label": label,
        }
        if extra:
            entry["extra"] = extra
        with open(self.root / "activity.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def activity(self, limit: int = 100, org_id: str | None = None) -> list[dict]:
        path = self.root / "activity.jsonl"
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()[-2000:]
        out = []
        for raw in reversed(lines):
            text = raw.strip()
            if not text:
                continue
            try:
                entry = json.loads(text)
            except json.JSONDecodeError:
                continue
            if org_id and entry.get("organization_id") != org_id:
                continue
            out.append(entry)
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------------
    # index + search
    # ------------------------------------------------------------------
    def invalidate(self) -> None:
        self._index_cache = None

    def _index_path(self) -> Path:
        return self.root / "index.json"

    def index(self, force: bool = False) -> dict:
        if not force and self._index_cache is not None:
            return self._index_cache
        built = self.build_index()
        self._index_cache = built
        return built

    def build_index(self) -> dict:
        """Scan the filesystem. Safe to run after manual edits by an agent."""
        entries: list[dict] = []
        orgs = self.list_orgs()
        for org in orgs:
            org_id = org["id"]
            org_name = org.get("name") or org_id
            entries.append(
                {
                    "type": "organizations",
                    "collection": "organizations",
                    "id": org_id,
                    "organization_id": org_id,
                    "organization": org_name,
                    "title": org_name,
                    "subtitle": org.get("description")
                    or " ".join(filter(None, [org.get("city"), org.get("country")])),
                    "updated_at": org.get("updated_at") or "",
                    "tags": org.get("tags") or [],
                    "url": f"/o/{org_id}",
                }
            )
            for collection in ORG_COLLECTIONS:
                if collection == "attachments":
                    continue
                for rec in self.list_records(org_id, collection):
                    entries.append(
                        {
                            "type": collection,
                            "collection": collection,
                            "id": rec["id"],
                            "organization_id": org_id,
                            "organization": org_name,
                            "title": rec.get("name") or rec.get("title") or rec["id"],
                            "subtitle": self._subtitle(collection, rec),
                            "updated_at": rec.get("updated_at") or "",
                            "tags": rec.get("tags") or [],
                            "url": f"/o/{org_id}/{collection}/{rec['id']}",
                        }
                    )
                if collection == "documents":
                    for rec in self.list_records(org_id, "documents"):
                        body = self.read_doc_body(org_id, rec["id"])
                        for entry in entries:
                            if entry["id"] == rec["id"] and entry["collection"] == "documents":
                                entry["search_text"] = body[:8000]
            for att in self.list_records(org_id, "attachments"):
                entries.append(
                    {
                        "type": "attachments",
                        "collection": "attachments",
                        "id": att["id"],
                        "organization_id": org_id,
                        "organization": org_name,
                        "title": att.get("filename") or att["id"],
                        "subtitle": att.get("description") or att.get("mime_type") or "file",
                        "updated_at": att.get("updated_at") or "",
                        "tags": att.get("tags") or [],
                        "url": f"/o/{org_id}/attachments/{att['id']}",
                    }
                )
        payload = {
            "generated_at": iso(),
            "count": len(entries),
            "organizations": len(orgs),
            "entries": entries,
        }
        with contextlib.suppress(OSError):
            write_json(self._index_path(), payload)
        return payload

    @staticmethod
    def _subtitle(collection: str, rec: dict) -> str:
        if collection == "configurations":
            return " · ".join(
                filter(
                    None,
                    [
                        rec.get("configuration_type") or rec.get("configuration_type_name"),
                        rec.get("serial_number"),
                        rec.get("primary_ip"),
                    ],
                )
            )
        if collection == "passwords":
            return rec.get("username") or rec.get("password_folder") or "password"
        if collection == "contacts":
            return " · ".join(filter(None, [rec.get("title"), rec.get("email")]))
        if collection == "locations":
            parts = [rec.get("city"), rec.get("region"), rec.get("country")]
            return " · ".join(filter(None, parts))
        if collection == "domains":
            return rec.get("registrar") or "domain"
        if collection == "ssl_certificates":
            return rec.get("common_name") or rec.get("issuer") or "certificate"
        if collection == "flexible_assets":
            return rec.get("flexible_asset_type_name") or "flexible asset"
        if collection == "documents":
            return rec.get("folder") or "document"
        if collection == "networks":
            return rec.get("network_type") or "network"
        if collection == "vendors":
            return rec.get("account_number") or "vendor"
        if collection == "websites":
            return rec.get("url") or "website"
        return ""

    # ------------------------------------------------------------------
    # cleanup helper
    # ------------------------------------------------------------------
    @staticmethod
    def _clean(record: dict) -> dict:
        return {k: v for k, v in record.items() if not k.startswith("_")}
