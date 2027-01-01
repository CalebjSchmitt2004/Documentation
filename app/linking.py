"""Cross-record links.

Everything in the vault can point at everything else. Rather than sprinkle
``"collection:id"`` string handling through the views, all of it lives here.

A link reference is a plain string::

    configurations:cfg_20260101090000_ab12cd      a normal record
    networks:net_20260101090000_ab12cd            a normal record
    subnets:sub_10_10_1_0_24                      an IPAM subnet (not a record)
    racks:rck_20260101090000_ab12cd               a rack (is a record)
    rackdevices:rack_id/device_id                 a device placed in a rack

**Links are bidirectional by scan, not by mirroring.** Only the record you edit
carries the reference; the other side finds it by looking for its own ref in
every other record's ``related_ids``. That means a link can never rot on one
side, and there is nothing to keep in sync in two files.
"""

from __future__ import annotations

from typing import Any, Iterable

#: Collections that can be a link target and their display labels. Order is the
#: order the picker groups them in.
LINKABLE: list[tuple[str, str]] = [
    ("configurations", "Configurations"),
    ("networks", "Networks"),
    ("racks", "Racks"),
    ("passwords", "Passwords"),
    ("documents", "Documents"),
    ("contacts", "Contacts"),
    ("locations", "Locations"),
    ("domains", "Domains"),
    ("ssl_certificates", "SSL Certificates"),
    ("flexible_assets", "Flexible Assets"),
    ("checklists", "Checklists"),
    ("vendors", "Vendors"),
    ("websites", "Websites"),
]

LINK_LABELS: dict[str, str] = dict(LINKABLE)
LINK_LABELS["subnets"] = "IPAM Subnets"
LINK_LABELS["rackdevices"] = "Rack Devices"

#: Which field on a target record makes the best human-readable title.
TITLE_FIELDS: dict[str, tuple[str, ...]] = {
    "configurations": ("name",),
    "networks": ("name", "subnet"),
    "racks": ("name",),
    "passwords": ("name",),
    "documents": ("name",),
    "contacts": ("name",),
    "locations": ("name",),
    "domains": ("name",),
    "ssl_certificates": ("common_name", "name"),
    "flexible_assets": ("name",),
    "checklists": ("name",),
    "vendors": ("name",),
    "websites": ("name",),
    "subnets": ("name", "network"),
}

#: A second line under the title in the picker — the thing that tells two
#: similarly named records apart.
SUBTITLE_FIELDS: dict[str, tuple[str, ...]] = {
    "configurations": ("configuration_type", "primary_ip", "serial_number"),
    "networks": ("network_type", "subnet", "vlan_id"),
    "racks": ("location", "u_height"),
    "passwords": ("username", "password_folder"),
    "documents": ("folder",),
    "contacts": ("title", "email"),
    "locations": ("city", "region"),
    "domains": ("registrar",),
    "ssl_certificates": ("issuer",),
    "flexible_assets": ("flexible_asset_type_name",),
    "checklists": ("description",),
    "vendors": ("account_number",),
    "websites": ("url",),
    "subnets": ("network", "vlan"),
}


# ---------------------------------------------------------------------------
# refs
# ---------------------------------------------------------------------------
def make_ref(collection: str, rec_id: str) -> str:
    return f"{collection}:{rec_id}"


def parse_ref(ref: Any) -> tuple[str, str] | None:
    """``"configurations:cfg_1"`` -> ``("configurations", "cfg_1")``."""
    if not isinstance(ref, str) or ":" not in ref:
        return None
    collection, rec_id = ref.split(":", 1)
    collection, rec_id = collection.strip(), rec_id.strip()
    if not collection or not rec_id:
        return None
    return collection, rec_id


def ref_collection(ref: Any) -> str:
    parsed = parse_ref(ref)
    return parsed[0] if parsed else ""


def dedupe(refs: Iterable[Any]) -> list[str]:
    """Drop blanks and duplicates, keep first-seen order."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in refs or []:
        ref = str(raw or "").strip()
        if not ref or ref in seen or not parse_ref(ref):
            continue
        seen.add(ref)
        out.append(ref)
    return out


def title_of(collection: str, record: dict) -> str:
    for key in TITLE_FIELDS.get(collection, ("name", "title")):
        value = record.get(key)
        if value:
            return str(value)
    return str(record.get("id", ""))


def subtitle_of(collection: str, record: dict) -> str:
    parts = []
    for key in SUBTITLE_FIELDS.get(collection, ()):
        value = record.get(key)
        if value not in (None, "", 0, "0"):
            parts.append(str(value))
    return " · ".join(parts[:3])


# ---------------------------------------------------------------------------
# resolving a ref into something a template can render
# ---------------------------------------------------------------------------
def resolve(store, org_id: str, ref: str) -> dict | None:
    """Turn a ref into ``{collection, id, title, subtitle, url_path, icon}``.

    Returns ``None`` when the target is gone — a dangling link is a fact of
    life in a file-backed vault, so callers render nothing rather than error.
    """
    parsed = parse_ref(ref)
    if not parsed:
        return None
    collection, rec_id = parsed

    if collection == "subnets":
        from .ipam import Ipam
        from .storage import NotFound

        try:
            subnet = Ipam(store).get_subnet(org_id, rec_id)
        except NotFound:
            return None
        return {
            "ref": ref,
            "collection": collection,
            "id": rec_id,
            "title": subnet.get("name") or subnet.get("network") or rec_id,
            "subtitle": " · ".join(
                filter(None, [subnet.get("network"), f"VLAN {subnet['vlan']}" if subnet.get("vlan") else ""])
            ),
            "url_path": f"/o/{org_id}/ipam/{rec_id}",
            "icon": "network",
        }

    if collection == "rackdevices":
        # rack_id/device_id — resolved by the rack view, not here
        return None

    from .storage import NotFound

    try:
        record = store.get_record(org_id, collection, rec_id)
    except NotFound:
        return None
    return {
        "ref": ref,
        "collection": collection,
        "id": rec_id,
        "title": title_of(collection, record),
        "subtitle": subtitle_of(collection, record),
        "url_path": f"/o/{org_id}/{collection}/{rec_id}",
        "icon": _icon_for(collection),
    }


def _icon_for(collection: str) -> str:
    from .schemas import COLLECTION_META

    if collection == "subnets":
        return "network"
    return COLLECTION_META.get(collection, {}).get("icon", "link")


# ---------------------------------------------------------------------------
# inbound links (who points at me?)
# ---------------------------------------------------------------------------
def inbound(store, org_id: str, collection: str, rec_id: str) -> list[dict]:
    """Every record that carries a link to ``(collection, rec_id)``."""
    wanted = make_ref(collection, rec_id)
    out: list[dict] = []
    for coll, _label in LINKABLE:
        for other in store.list_records(org_id, coll):
            if coll == collection and other.get("id") == rec_id:
                continue
            if wanted in (other.get("related_ids") or []):
                out.append(
                    {
                        "collection": coll,
                        "id": other["id"],
                        "title": title_of(coll, other),
                        "subtitle": subtitle_of(coll, other),
                        "url_path": f"/o/{org_id}/{coll}/{other['id']}",
                        "icon": _icon_for(coll),
                        "ref": make_ref(coll, other["id"]),
                    }
                )
    return out


def all_for(store, org_id: str, collection: str, rec_id: str, outbound_refs: list) -> list[dict]:
    """Outbound links resolved + inbound links, de-duplicated, annotated."""
    out: list[dict] = []
    seen: set[str] = set()
    for ref in dedupe(outbound_refs or []):
        row = resolve(store, org_id, ref)
        if row and row["ref"] not in seen:
            seen.add(row["ref"])
            row["direction"] = "out"
            out.append(row)
    for row in inbound(store, org_id, collection, rec_id):
        if row["ref"] not in seen:
            seen.add(row["ref"])
            row["direction"] = "in"
            out.append(row)
    return out


# ---------------------------------------------------------------------------
# picker payload
# ---------------------------------------------------------------------------
def picker_groups(store, org_id: str, exclude: str = "") -> list[dict]:
    """Grouped, searchable choices for the Related Items picker."""
    from .ipam import Ipam

    groups: list[dict] = []
    for coll, label in LINKABLE:
        entries = []
        for rec in store.list_records(org_id, coll):
            ref = make_ref(coll, rec["id"])
            if ref == exclude:
                continue
            entries.append(
                {
                    "value": ref,
                    "label": title_of(coll, rec),
                    "sub": subtitle_of(coll, rec),
                    "collection": coll,
                }
            )
        if entries:
            groups.append({"collection": coll, "label": label, "entries": entries})

    # IPAM subnets are not records, so they need their own pass.
    try:
        subnets = Ipam(store).list_subnets(org_id)
    except Exception:
        subnets = []
    entries = [
        {
            "value": make_ref("subnets", sub["id"]),
            "label": sub.get("name") or sub.get("network") or sub["id"],
            "sub": " · ".join(
                filter(None, [sub.get("network"), f"VLAN {sub['vlan']}" if sub.get("vlan") else ""])
            ),
            "collection": "subnets",
        }
        for sub in subnets
        if make_ref("subnets", sub["id"]) != exclude
    ]
    if entries:
        groups.append({"collection": "subnets", "label": LINK_LABELS["subnets"], "entries": entries})
    return groups


def summarize_selection(store, org_id: str, refs: Iterable[Any]) -> dict:
    """Counts per collection, for the picker's collapsed summary line."""
    counts: dict[str, int] = {}
    for ref in dedupe(refs):
        coll = ref_collection(ref)
        if coll:
            counts[coll] = counts.get(coll, 0) + 1
    return {
        "total": sum(counts.values()),
        "counts": [
            {"collection": coll, "label": LINK_LABELS.get(coll, coll), "count": n}
            for coll, n in sorted(counts.items(), key=lambda kv: -kv[1])
        ],
    }
