"""JSON:API-flavoured REST API.

The shape mirrors the IT Glue public API closely enough that existing scripts and
AI agents have an easy time: ``data`` / ``attributes`` / ``relationships``,
``page[number]`` + ``page[size]`` paging, ``filter[...]`` filtering,
``sort`` and ``include``.

Everything is also readable straight off disk as JSON + Markdown, so this API is
a convenience, not the only way in.
"""

from __future__ import annotations

import mimetypes

from flask import Blueprint, current_app, g, jsonify, request, send_file

from .accounts import visible_orgs
from .api_compat import (
    UPSTREAM_RESOURCES,
    UPSTREAM_SUPPORTED,
    document_envelope,
    from_itglue_attributes,
    migration_report,
    serialize_itglue,
)
from .schemas import (
    COLLECTION_META,
    CONFIGURATION_TYPES,
    DOCUMENT_FOLDERS,
    EXPIRATION_SOURCES,
    PASSWORD_FOLDERS,
    fields_for,
)
from .storage import ORG_COLLECTIONS, NotFound, new_id
from .utils import iso, safe_filename

bp = Blueprint("api", __name__, url_prefix="/api/v1")

API_COLLECTIONS = {
    "organizations": "organizations",
    "configurations": "configurations",
    "contacts": "contacts",
    "locations": "locations",
    "passwords": "passwords",
    "domains": "domains",
    "ssl-certificates": "ssl_certificates",
    "flexible-assets": "flexible_assets",
    "flexible-asset-types": "flexible_asset_types",
    "documents": "documents",
    "attachments": "attachments",
    "networks": "networks",
    "racks": "racks",
    "vendors": "vendors",
    "websites": "websites",
    "checklists": "checklists",
}

TYPE_NAMES = {v: k for k, v in API_COLLECTIONS.items()}


def store():
    return current_app.extensions["store"]


def wants_itglue() -> bool:
    """True when the caller asked for IT Glue's exact attribute naming."""
    if request.args.get("format") == "itglue":
        return True
    accept = (request.headers.get("Accept") or "").lower()
    return "application/vnd.api+json" in accept or "itglue" in accept


def base_url() -> str:
    return request.host_url.rstrip("/")


def actor() -> str:
    return getattr(g, "username", "system")


def error(status: int, detail: str, code: str = "error"):
    return jsonify({"errors": [{"status": str(status), "title": code, "detail": detail}]}), status


def serialize(resource_type: str, rec: dict, include_body: bool = False) -> dict:
    attrs = {
        k: v
        for k, v in rec.items()
        if k not in {"id", "_collection", "organization_id"} and not k.startswith("_")
    }
    if resource_type == "attachments":
        attrs.pop("stored_name", None)
    return {
        "id": rec["id"],
        "type": resource_type,
        "attributes": attrs,
        "relationships": {
            "organization": {"data": {"type": "organizations", "id": rec.get("organization_id")}},
        },
        "links": {"self": f"/api/v1/{resource_type}/{rec['id']}"},
    }


def paginate(records: list[dict]) -> tuple[list[dict], dict]:
    try:
        number = max(1, int(request.args.get("page[number]", request.args.get("page", 1))))
    except ValueError:
        number = 1
    try:
        size = min(
            1000, max(1, int(request.args.get("page[size]", request.args.get("page_size", 50))))
        )
    except ValueError:
        size = 50
    total = len(records)
    start = (number - 1) * size
    meta = {
        "current-page": number,
        "next-page": number + 1 if start + size < total else None,
        "prev-page": number - 1 if number > 1 else None,
        "total-pages": max(1, (total + size - 1) // size),
        "total-count": total,
        "page-size": size,
    }
    return records[start : start + size], meta


def apply_filters(records: list[dict]) -> list[dict]:
    for key, value in request.args.items():
        if key.startswith("filter["):
            field = key[7:-1]
            needle = value.lower()
            records = [r for r in records if needle in str(r.get(field, "")).lower()]
        elif key.startswith("filter_"):
            field = key[7:]
            needle = value.lower()
            records = [r for r in records if needle in str(r.get(field, "")).lower()]
    q = request.args.get("q")
    if q:
        needle = q.lower()
        records = [r for r in records if needle in " ".join(str(v) for v in r.values()).lower()]
    return records


def apply_sort(records: list[dict]) -> list[dict]:
    sort = request.args.get("sort")
    if not sort:
        return records
    desc = sort.startswith("-")
    field = sort.lstrip("-")
    return sorted(records, key=lambda r: str(r.get(field, "")).lower(), reverse=desc)


# ---------------------------------------------------------------------------
# index / meta
# ---------------------------------------------------------------------------
@bp.get("/")
def api_index():
    return jsonify(
        {
            "data": {
                "version": current_app.config["APP_VERSION"],
                "storage": "filesystem (json + markdown + raw files)",
                "endpoints": sorted({f"/api/v1/{k}" for k in API_COLLECTIONS}),
                "pagination": "page[number]=1&page[size]=50",
                "filtering": "filter[name]=value",
                "sorting": "sort=name or sort=-updated_at",
            }
        }
    )


@bp.get("/openapi.json")
def openapi():
    paths = {}
    for slug, _coll in API_COLLECTIONS.items():
        paths[f"/api/v1/{slug}"] = {
            "get": {"summary": f"List {slug}", "tags": [slug]},
            "post": {"summary": f"Create {slug}", "tags": [slug]},
        }
        paths[f"/api/v1/{slug}/{{id}}"] = {
            "get": {"summary": f"Show {slug}", "tags": [slug]},
            "patch": {"summary": f"Update {slug}", "tags": [slug]},
            "delete": {"summary": f"Delete {slug}", "tags": [slug]},
        }
    return jsonify(
        {
            "openapi": "3.0.0",
            "info": {"title": "Documentation API", "version": current_app.config["APP_VERSION"]},
            "servers": [{"url": "/api/v1"}],
            "paths": paths,
        }
    )


# ---------------------------------------------------------------------------
# generic collection endpoints
# ---------------------------------------------------------------------------
VIRTUAL_COLLECTIONS = {
    "configuration-types": (
        "configuration_types",
        [
            {"id": t["name"], "name": t["name"], "kind": "Configuration", "fields": t["fields"]}
            for t in CONFIGURATION_TYPES
        ],
    ),
    "configuration-statuses": (
        "configuration_statuses",
        [{"id": s, "name": s} for s in ("Active", "Inactive", "Planned", "Retired")],
    ),
    "password-folders": ("password_folders", [{"id": f, "name": f} for f in PASSWORD_FOLDERS if f]),
    "document-folders": ("document_folders", [{"id": f, "name": f} for f in DOCUMENT_FOLDERS if f]),
}


@bp.get("/<slug>")
def api_list(slug: str):
    # IT Glue names resources with kebab-case; accept both spellings.
    slug = slug.replace("_", "-")

    if slug in VIRTUAL_COLLECTIONS:
        resource, rows = VIRTUAL_COLLECTIONS[slug]
        if slug == "configuration-types":
            payload = [
                {
                    "id": r["name"],
                    "type": resource,
                    "attributes": {k: v for k, v in r.items() if k != "id"},
                }
                for r in rows
            ]
        else:
            payload = [
                {"id": r["id"], "type": resource, "attributes": {"name": r["name"]}} for r in rows
            ]
        return jsonify({"data": payload, "meta": {"total-count": len(payload)}})

    coll = API_COLLECTIONS.get(slug)
    if not coll:
        return error(404, f"Unknown resource '{slug}'")
    st = store()

    if coll == "organizations":
        records = visible_orgs(st.list_orgs())
        for r in records:
            r.setdefault("organization_id", r["id"])
    elif coll == "flexible_asset_types":
        records = st.list_fatypes()
        for r in records:
            r.setdefault("organization_id", "")
    else:
        org_filter = request.args.get("organization_id") or request.args.get(
            "filter[organization_id]"
        )
        records = []
        for org in visible_orgs(st.list_orgs()):
            if org_filter and org["id"] != org_filter:
                continue
            records.extend(st.list_records(org["id"], coll))

    records = apply_sort(apply_filters(records))
    rows, meta = paginate(records)
    if wants_itglue():
        return jsonify(
            document_envelope(
                slug,
                rows,
                page=meta["current-page"],
                size=meta["page-size"],
                total=meta["total-count"],
                base_url=base_url(),
            )
        )
    return jsonify(
        {
            "data": [serialize(TYPE_NAMES.get(coll, slug), r) for r in rows],
            "meta": meta,
            "links": {"self": request.path},
        }
    )


@bp.post("/<slug>")
def api_create(slug: str):
    coll = API_COLLECTIONS.get(slug)
    if not coll:
        return error(404, f"Unknown resource '{slug}'")
    st = store()
    payload = request.get_json(silent=True) or {}
    attrs = payload.get("data", {}).get("attributes", payload)
    attrs = from_itglue_attributes(attrs)  # accept IT Glue spelling
    org_id = attrs.get("organization_id") or payload.get("data", {}).get("relationships", {}).get(
        "organization", {}
    ).get("data", {}).get("id")

    if coll == "organizations":
        name = (attrs.get("name") or "").strip()
        if not name:
            return error(422, "name is required")
        org_id = st.unique_org_id(name)
        now = iso()
        meta = {
            **attrs,
            "id": org_id,
            "name": name,
            "created_at": now,
            "updated_at": now,
            "created_by": actor(),
            "updated_by": actor(),
        }
        st.save_org(meta)
        st.log_activity(actor(), "create", "organizations", org_id, org_id, name)
        st.build_index()
        return jsonify({"data": serialize("organizations", meta)}), 201

    # Flexible asset *types* are global — they do not belong to an organization.
    if coll == "flexible_asset_types":
        if not (attrs.get("name") or "").strip():
            return error(422, "name is required")
        saved = st.save_fatype(
            {
                **attrs,
                "id": attrs.get("id") or new_id("flexible_asset_types"),
            }
        )
        st.build_index()
        return jsonify({"data": serialize("flexible-asset-types", saved)}), 201

    if not org_id:
        return error(422, "organization_id is required")
    if not st.org_exists(org_id):
        return error(404, f"Organization {org_id} not found")

    body = attrs.pop("body_markdown", None)
    rec = st.create_record(org_id, coll, attrs, actor())
    if coll == "documents" and body is not None:
        st.write_doc_body(org_id, rec["id"], body)
    st.build_index()
    return jsonify({"data": serialize(TYPE_NAMES.get(coll, slug), rec)}), 201


@bp.get("/<slug>/<rec_id>")
def api_show(slug: str, rec_id: str):
    coll = API_COLLECTIONS.get(slug)
    if not coll:
        return error(404, f"Unknown resource '{slug}'")
    st = store()
    if coll == "organizations":
        try:
            org = st.get_org(rec_id)
        except NotFound:
            return error(404, "Organization not found")
        org["organization_id"] = rec_id
        return jsonify({"data": serialize("organizations", org)})
    if coll == "flexible_asset_types":
        try:
            fat = st.get_fatype(rec_id)
        except NotFound:
            return error(404, "Flexible asset type not found")
        return jsonify({"data": serialize("flexible-asset-types", fat)})

    for org in visible_orgs(st.list_orgs()):
        try:
            rec = st.get_record(org["id"], coll, rec_id)
        except NotFound:
            continue
        if coll == "documents":
            rec["body_markdown"] = st.read_doc_body(org["id"], rec_id)
        if wants_itglue():
            return jsonify({"data": serialize_itglue(slug, rec, base_url())})
        out = serialize(TYPE_NAMES.get(coll, slug), rec)
        if coll == "documents":
            out["attributes"]["body_markdown"] = rec["body_markdown"]
        return jsonify({"data": out})
    return error(404, "Record not found")


@bp.patch("/<slug>/<rec_id>")
@bp.put("/<slug>/<rec_id>")
def api_update(slug: str, rec_id: str):
    coll = API_COLLECTIONS.get(slug)
    if not coll:
        return error(404, f"Unknown resource '{slug}'")
    st = store()
    payload = request.get_json(silent=True) or {}
    attrs = payload.get("data", {}).get("attributes", payload)
    attrs = from_itglue_attributes(attrs)

    if coll == "organizations":
        try:
            org = st.get_org(rec_id)
        except NotFound:
            return error(404, "Organization not found")
        updated = {**org, **attrs, "id": rec_id, "updated_at": iso(), "updated_by": actor()}
        st.save_org(updated)
        st.build_index()
        return jsonify({"data": serialize("organizations", updated)})

    if coll == "flexible_asset_types":
        try:
            fat = st.get_fatype(rec_id)
        except NotFound:
            return error(404, "Flexible asset type not found")
        saved = st.save_fatype({**fat, **attrs, "id": rec_id})
        st.build_index()
        return jsonify({"data": serialize("flexible-asset-types", saved)})

    for org in visible_orgs(st.list_orgs()):
        try:
            st.get_record(org["id"], coll, rec_id)
        except NotFound:
            continue
        body = attrs.pop("body_markdown", None)
        rec = st.update_record(org["id"], coll, rec_id, attrs, actor())
        if coll == "documents" and body is not None:
            st.write_doc_body(org["id"], rec_id, body)
        st.build_index()
        if coll == "documents":
            rec["body_markdown"] = st.read_doc_body(org["id"], rec_id)
        if wants_itglue():
            return jsonify({"data": serialize_itglue(slug, rec, base_url())})
        out = serialize(TYPE_NAMES.get(coll, slug), rec)
        if coll == "documents":
            out["attributes"]["body_markdown"] = rec["body_markdown"]
        return jsonify({"data": out})
    return error(404, "Record not found")


@bp.delete("/<slug>/<rec_id>")
def api_delete(slug: str, rec_id: str):
    coll = API_COLLECTIONS.get(slug)
    if not coll:
        return error(404, f"Unknown resource '{slug}'")
    st = store()
    if coll == "organizations":
        try:
            st.get_org(rec_id)
        except NotFound:
            return error(404, "Organization not found")
        st.delete_org(rec_id, actor())
        st.build_index()
        return ("", 204)
    if coll == "flexible_asset_types":
        st.delete_fatype(rec_id)
        st.build_index()
        return ("", 204)
    for org in visible_orgs(st.list_orgs()):
        try:
            st.get_record(org["id"], coll, rec_id)
        except NotFound:
            continue
        st.delete_record(org["id"], coll, rec_id, actor())
        st.build_index()
        return ("", 204)
    return error(404, "Record not found")


# ---------------------------------------------------------------------------
# attachments
# ---------------------------------------------------------------------------
@bp.post("/attachments/upload")
def api_upload():
    st = store()
    org_id = request.form.get("organization_id") or request.args.get("organization_id")
    if not org_id or not st.org_exists(org_id):
        return error(422, "valid organization_id is required")
    upload = request.files.get("file") or request.files.get("attachment")
    if not upload or not upload.filename:
        return error(422, "file is required")
    filename = safe_filename(upload.filename)
    data = upload.read()
    rec = st.create_record(org_id, "attachments", {"filename": filename}, actor())
    stored = st.store_attachment_bytes(org_id, rec["id"], filename, data)
    rec = st.update_record(
        org_id,
        "attachments",
        rec["id"],
        {
            "stored_name": stored,
            "size": len(data),
            "mime_type": upload.mimetype
            or mimetypes.guess_type(filename)[0]
            or "application/octet-stream",
        },
        actor(),
    )
    st.build_index()
    return jsonify({"data": serialize("attachments", rec)}), 201


@bp.get("/attachments/<rec_id>/download")
def api_download(rec_id: str):
    st = store()
    for org in visible_orgs(st.list_orgs()):
        try:
            att = st.get_record(org["id"], "attachments", rec_id)
        except NotFound:
            continue
        path = st.attachment_file_path(org["id"], att)
        if not path:
            return error(404, "File missing on disk")
        st.log_activity(
            actor(), "download", "attachments", rec_id, org["id"], att.get("filename", "")
        )
        return send_file(path, as_attachment=True, download_name=att.get("filename") or path.name)
    return error(404, "Attachment not found")


# ---------------------------------------------------------------------------
# helpers AI agents like
# ---------------------------------------------------------------------------
@bp.get("/search")
def api_search():
    st = store()
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify({"data": []})
    rows = []
    for entry in st.index()["entries"]:
        hay = " ".join(
            str(entry.get(k, "")) for k in ("title", "subtitle", "organization", "search_text")
        ).lower()
        if q in hay:
            rows.append({k: v for k, v in entry.items() if k != "search_text"})
    rows, meta = paginate(rows)
    return jsonify({"data": rows, "meta": meta})


@bp.get("/expirations")
def api_expirations():
    from .views import collect_expirations

    st = store()
    try:
        within = int(request.args.get("within_days", 365))
    except ValueError:
        within = 365
    return jsonify({"data": collect_expirations(st, st.list_orgs(), within_days=within)})


@bp.get("/itglue")
def api_upstream_compat():
    """How this vault maps onto the IT Glue public API."""
    return jsonify(
        {
            "native_attribute_style": "snake_case",
            "itglue_attribute_style": "kebab-case",
            "how_to_request_itglue_shapes": {
                "accept_header": "Accept: application/vnd.api+json",
                "query_param": "?format=itglue",
            },
            "supported_resources": UPSTREAM_SUPPORTED,
            "upstream_resources_not_implemented": [
                r for r in UPSTREAM_RESOURCES if r not in UPSTREAM_SUPPORTED
            ],
            "upstream_api": migration_report(),
            "notes": [
                "IDs are strings here; IT Glue uses integers.",
                "Upstream auth is an x-api-key header; here it is HTTP Basic Auth.",
                ("filter[field]=value is substring here, exact-match for filter[name] in IT Glue."),
                "page[number] / page[size] behave the same (max page size 1000).",
                (
                    "Document bodies are stored as Markdown files and exposed as "
                    "rendered-content / body_markdown."
                ),
            ],
        }
    )


@bp.get("/schema")
def api_schema():
    return jsonify(
        {
            "collections": {
                c: {"label": m["label"], "singular": m["singular"], "blurb": m["blurb"]}
                for c, m in COLLECTION_META.items()
            },
            "fields": {
                c: [f.to_dict() for f in fields_for(c)]
                for c in ORG_COLLECTIONS
                if c != "attachments"
            },
            "expiration_sources": EXPIRATION_SOURCES,
            "storage_layout": {
                "organizations": "data/organizations/<org-id>/organization.json",
                "records": "data/organizations/<org-id>/<collection>/<id>.json",
                "documents": "data/organizations/<org-id>/documents/<id>.json + <id>.md",
                "attachments": "data/organizations/<org-id>/attachments/<id>.json "
                "+ files/<id>__<original name>",
                "revisions": "data/organizations/<org-id>/revisions/<collection>/<id>/*",
                "activity": "data/activity.jsonl",
                "index": "data/index.json",
            },
        }
    )


# ---------------------------------------------------------------------------
# Racks, as an agent needs them
# ---------------------------------------------------------------------------
@bp.get("/racks/<org_id>/<rack_id>")
def api_rack(org_id: str, rack_id: str):
    """A rack's elevation exactly as the editor computes it.

    Returned whole — devices, ports, resolved cables, the VLAN legend — because
    an agent reading a rack wants one document, not four round trips.
    """
    from .racks import Racks
    from .storage import NotFound

    racks = Racks(store())
    try:
        elevation = racks.elevation(org_id, rack_id)
    except NotFound:
        return error(404, f"Rack {rack_id} not found")
    return jsonify(
        {
            "data": {
                "rack": elevation["rack"],
                "height": elevation["height"],
                "used_units": elevation["used_units"],
                "devices": [
                    {
                        "id": d.get("id"),
                        "label": d.get("label"),
                        "device_type": d.get("device_type"),
                        "unit": d.get("unit"),
                        "height": d.get("height"),
                        "face": d.get("face"),
                        "full_depth": d.get("full_depth"),
                        "configuration_id": d.get("configuration_id"),
                        "ports": d.get("ports", []),
                        "children": d.get("children", []),
                    }
                    for d in elevation["devices"]
                ],
                "links": [
                    {
                        "id": link.get("id"),
                        "from": link.get("from_label"),
                        "from_port": link.get("from_port"),
                        "to": link.get("to_label"),
                        "to_port": link.get("to_port"),
                        "vlan_id": link.get("vlan_id"),
                        "network_name": link.get("network_name"),
                        "kind": link.get("kind"),
                        "colour": link.get("colour"),
                    }
                    for link in elevation["links"]
                ],
                "vlans": elevation["vlans"],
            }
        }
    )


@bp.get("/racks/<org_id>")
def api_racks(org_id: str):
    from .racks import Racks

    overview = Racks(store()).org_overview(org_id)
    return jsonify({"data": overview["racks"], "totals": overview["totals"]})


# ---------------------------------------------------------------------------
# Networks and their IPAM state, joined
# ---------------------------------------------------------------------------
@bp.get("/networks/<org_id>/<net_id>/ipam")
def api_network_ipam(org_id: str, net_id: str):
    """The IPAM side of one network: subnet, statistics and its devices."""
    from .netsync import network_devices, network_summary
    from .storage import NotFound

    st = store()
    try:
        network = st.get_record(org_id, "networks", net_id)
    except NotFound:
        return error(404, f"Network {net_id} not found")
    summary = network_summary(st, org_id, network)
    return jsonify(
        {
            "data": {
                "network": network,
                "ipam_enabled": summary["ipam_enabled"],
                "subnet": summary["subnet"],
                "stats": summary["stats"],
                "devices": [
                    {
                        "id": d["id"],
                        "name": d.get("name"),
                        "configuration_type": d.get("configuration_type"),
                        "primary_ip": d.get("primary_ip"),
                        "mac_address": d.get("mac_address"),
                        "vlan_id": d.get("vlan_id"),
                        "rack_id": d.get("rack_id"),
                    }
                    for d in network_devices(st, org_id, network)
                ],
            }
        }
    )
