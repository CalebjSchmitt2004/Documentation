"""HTML routes."""

from __future__ import annotations

import contextlib
import io
import json
import mimetypes
import re

import pyotp
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from .markdown_util import render_markdown
from .schemas import (
    COLLECTION_META,
    CONFIGURATION_TYPES,
    EXPIRATION_SOURCES,
    SIDEBAR_GROUPS,
    fields_for,
    table_columns,
)
from .storage import ORG_COLLECTIONS, NotFound, new_id
from .utils import (
    coerce_bool,
    days_until,
    human_size,
    iso,
    safe_filename,
    slugify,
    utcnow,
)

bp = Blueprint("views", __name__)

RECORD_COLLECTIONS = [c for c in ORG_COLLECTIONS if c != "attachments"]

GLOBAL_COLLECTIONS = [
    "configurations",
    "passwords",
    "documents",
    "attachments",
    "flexible_assets",
    "contacts",
    "domains",
    "ssl_certificates",
]


def store():
    return current_app.extensions["store"]


def actor() -> str:
    return getattr(g, "username", "system")


# ---------------------------------------------------------------------------
# context
# ---------------------------------------------------------------------------
@bp.app_context_processor
def inject_globals():
    st = store()
    orgs = scoped_orgs()
    nav_counts = dict.fromkeys(GLOBAL_COLLECTIONS, 0)
    for org in orgs:
        for coll in GLOBAL_COLLECTIONS:
            # one unreadable group must not hide the rest of the sidebar
            with contextlib.suppress(OSError):
                nav_counts[coll] = nav_counts.get(coll, 0) + len(st.list_records(org["id"], coll))
    # When the request is inside an organization, the sidebar becomes
    # org-scoped with the Core Assets / Procedures / Apps & Services grouping.
    current_org = None
    view_args = request.view_args or {}
    org_id = view_args.get("org_id")
    if org_id:
        try:
            current_org = st.get_org(org_id)
        except Exception:
            current_org = None

    # Resolve settings first: everything below depends on the vault shape.
    settings = current_app.extensions["settings"]
    single_org = settings.is_single_org()
    primary_org = resolve_primary_org(orgs, settings)

    # Which optional collections this organization actually uses. This decides
    # the sidebar, the org tabs and the create menu, so switching Racks off
    # makes the app genuinely smaller rather than just hiding a link.
    from .modules import effective as _module_flags, group_for as _module_group

    module_flags = _module_flags(settings, current_org or primary_org)

    def _visible_groups(groups):
        """SIDEBAR_GROUPS is (collection, label, icon) tuples; normalise it."""
        shaped = [
            {
                "label": g["label"],
                "entries": [
                    {"collection": c, "label": l, "icon": i} for c, l, i in g["items"]
                ],
            }
            for g in groups
        ]
        return _module_group(shaped, module_flags)

    # In single-org mode the primary organization *is* the vault, so its
    # collections become top-level navigation (no Organizations page, no tree).
    sidebar_org_groups = []
    if single_org and primary_org:
        for group in _visible_groups(SIDEBAR_GROUPS):
            entries = []
            for item in group["entries"]:
                coll, label, icon = item["collection"], item["label"], item["icon"]
                entries.append(
                    {
                        "collection": coll,
                        "label": label,
                        "icon": icon,
                        "count": len(st.list_records(primary_org["id"], coll)),
                    }
                )
            sidebar_org_groups.append({"label": group["label"], "entries": entries})

    sidebar_groups = []
    sidebar_expiring = 0
    if current_org:
        for group in _visible_groups(SIDEBAR_GROUPS):
            items = []
            for item in group["entries"]:
                coll, label, icon = item["collection"], item["label"], item["icon"]
                items.append(
                    {
                        "collection": coll,
                        "label": label,
                        "icon": icon,
                        "count": len(st.list_records(current_org["id"], coll)),
                    }
                )
            sidebar_groups.append({"label": group["label"], "entries": items})
        sidebar_expiring = len(collect_expirations(st, [current_org], within_days=30))

    branding = settings.branding()
    appearance = settings.appearance()
    palette = settings.active_palette()

    # Multi-tenant: hide organizations the signed-in user may not see.
    from .accounts import access_mode, current_user, visible_orgs

    orgs = visible_orgs(orgs)

    # a lightweight count for the IPAM nav badge
    ipam_subnets = 0
    try:
        from .ipam import Ipam as _Ipam

        for _org in orgs:
            ipam_subnets += len(_Ipam(st).list_subnets(_org["id"]))
    except Exception:
        ipam_subnets = 0

    return {
        "ipam_subnets": ipam_subnets,
        "current_org": current_org,
        "sidebar_groups": sidebar_groups,
        "sidebar_expiring": sidebar_expiring,
        "app_name": branding.get("app_name") or current_app.config["APP_NAME"],
        "brand": current_app.config["APP_BRAND"],
        "branding": branding,
        "appearance": appearance,
        "palette": palette,
        "access_mode": access_mode(),
        "single_org": single_org,
        "primary_org": primary_org,
        "sidebar_org_groups": sidebar_org_groups,
        "multi_tenant": settings.accounts_enabled(),
        "version": current_app.config["APP_VERSION"],
        "collections": COLLECTION_META,
        "record_collections": RECORD_COLLECTIONS,
        "orgs": orgs,
        "nav_counts": nav_counts,
        "resolve_ref": lambda ref: _resolve_ref_for_template(st, ref, current_org),
        "module_flags": module_flags,
        "current_user": getattr(g, "username", ""),
        "user": current_user() if getattr(g, "user", None) else None,
    }


def _resolve_ref_for_template(st, ref, org) -> dict | None:
    """Resolve a related-item ref for a chip, or None when it has gone.

    Templates call this to render the chips already linked to a record; a
    dangling ref renders as a muted "missing" chip instead of crashing.
    """
    if not org:
        return None
    from .linking import resolve

    return resolve(st, org["id"], ref)


def resolve_primary_org(orgs: list[dict], settings) -> dict | None:
    """The organization that is the whole vault in single-org mode."""
    if not orgs:
        return None
    wanted = settings.primary_org_id()
    if wanted:
        for org in orgs:
            if org.get("id") == wanted:
                return org
    return orgs[0]


def scoped_orgs() -> list[dict]:
    """Organizations visible to the signed-in user, for list pages."""
    from .accounts import visible_orgs

    return visible_orgs(store().list_orgs())


def require_org_access(org_id: str) -> dict:
    """Load an organization, 404-ing if this user may not see it."""
    from .accounts import current_user

    org = get_org_or_404(org_id)
    user = current_user()
    if not user.is_admin and user.organizations and org_id not in user.organizations:
        abort(404)
    return org



def _module_enabled(org: dict | None, collection: str) -> bool:
    """Is this collection switched on for that organization?

    A disabled module is a 404 rather than a redirect: the section genuinely
    does not exist for that org, and pretending it does would leave dead links
    in search results and the command palette.
    """
    from .modules import enabled as _enabled

    return _enabled(current_app.extensions["settings"], org, collection)


def _org_form_modules(org: dict | None) -> list[dict]:
    """Every optional module, the global default, and this org's pin."""
    from .modules import OPTIONAL_MODULES, defaults as _defaults, overrides_for

    settings_store = current_app.extensions["settings"]
    globals_ = _defaults(settings_store)
    pins = overrides_for(org)
    out = []
    for m in OPTIONAL_MODULES:
        pin = pins.get(m["collection"])
        out.append(
            {
                **m,
                "global_on": globals_.get(m["collection"], True),
                "pin": "inherit" if pin is None else ("on" if pin else "off"),
            }
        )
    return out


def _render_org_form(org: dict | None, values: dict, status: int = 200):
    """Render the organization form, including its module overrides."""
    rendered = render_template(
        "org_form.html",
        page="organizations",
        org=org,
        values=values,
        modules=_org_form_modules(org),
    )
    return (rendered, status) if status != 200 else rendered


def get_org_or_404(org_id: str) -> dict:
    try:
        return store().get_org(org_id)
    except NotFound:
        abort(404)


def get_record_or_404(org_id: str, collection: str, rec_id: str) -> dict:
    if collection not in ORG_COLLECTIONS:
        abort(404)
    try:
        return store().get_record(org_id, collection, rec_id)
    except NotFound:
        abort(404)


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------
@bp.get("/")
def dashboard():
    st = store()
    orgs = scoped_orgs()

    # In single-org mode the dashboard must describe *that* organization, not
    # every one of them: otherwise the stat tiles and the sidebar disagree.
    settings_obj = current_app.extensions["settings"]
    single_org = settings_obj.is_single_org()
    primary_org = resolve_primary_org(orgs, settings_obj)
    if single_org and primary_org:
        orgs = [primary_org]

    visible_ids = {o["id"] for o in orgs}
    index = st.index()
    entries = (
        [e for e in index["entries"] if e.get("organization_id") in visible_ids]
        if single_org
        else index["entries"]
    )

    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry["collection"]] = counts.get(entry["collection"], 0) + 1

    expirations = collect_expirations(st, orgs, within_days=90)
    # Six is a feed, twelve is a page. The dashboard is a summary; the full log
    # lives at /activity, so this column stays scannable and does not push the
    # cards beside it out of view.
    if single_org and primary_org:
        # single-org: only this organization's activity, or the feed leaks the
        # names of records the sidebar no longer shows
        recent = st.activity(limit=6, org_id=primary_org["id"])
    else:
        recent = st.activity(limit=6)
    recent_docs = []
    for entry in sorted(entries, key=lambda e: e.get("updated_at") or "", reverse=True):
        if entry["collection"] == "documents":
            recent_docs.append(entry)
        if len(recent_docs) >= 5:
            break

    return render_template(
        "dashboard.html",
        page="dashboard",
        orgs=orgs,
        single_org=single_org,
        primary_org=primary_org,
        counts=counts,
        org_stats=build_org_stats(st, orgs),
        total_records=sum(counts.values()),
        expirations=expirations[:8],
        expiring_soon=[e for e in expirations if (e.get("days") or 0) <= 30],
        recent=recent,
        recent_docs=recent_docs,
        vault_stats=vault_stats(st, orgs),
    )


# Markdown noise we do not want in search snippets.
_MD_NOISE = re.compile(
    r"(^|\n)\s*\|?\s*:?-{2,}:?\s*(\||$)"  # table separators
    r"|^#{1,6}\s*"  # heading hashes
    r"|\*\*|__|`{1,3}"  # emphasis / code fences
    r"|^\s*[-*+]\s+\[[ xX]\]\s*"  # task list markers
    r"|^\s*[-*+]\s+"  # bullets
    r"|\|",
    re.MULTILINE,
)


def snippet(text: str, term: str, before: int = 90, after: int = 170) -> str:
    """A readable window around the first match, with Markdown stripped."""
    cleaned = _MD_NOISE.sub(" ", text)
    cleaned = re.sub(r"(?:\s*-{2,}\s*)+", " ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{2,}", "\n", cleaned).strip()
    if not term:
        return re.sub(r"\s+", " ", cleaned)[: before + after]
    idx = cleaned.lower().find(term.lower())
    if idx < 0:
        return re.sub(r"\s+", " ", cleaned)[: before + after]
    start = max(0, idx - before)
    end = min(len(cleaned), idx + after)
    out = re.sub(r"\s+", " ", cleaned[start:end]).strip()
    return ("…" if start else "") + out + ("…" if end < len(cleaned) else "")


def build_org_stats(st, orgs) -> dict:
    out: dict[str, dict[str, int]] = {}
    for org in orgs:
        bucket: dict[str, int] = {}
        for coll in RECORD_COLLECTIONS:
            bucket[coll] = len(st.list_records(org["id"], coll))
        out[org["id"]] = bucket
    return out


def vault_stats(st, orgs) -> dict:
    passwords = 0
    attachments = 0
    bytes_total = 0
    docs = 0
    for org in orgs:
        passwords += len(st.list_records(org["id"], "passwords"))
        docs += len(st.list_records(org["id"], "documents"))
        for att in st.list_records(org["id"], "attachments"):
            attachments += 1
            bytes_total += int(att.get("size") or 0)
    return {
        "passwords": passwords,
        "attachments": attachments,
        "bytes": bytes_total,
        "documents": docs,
    }


def collect_expirations(st, orgs, within_days: int | None = None) -> list[dict]:
    out = []
    for org in orgs:
        for collection, date_field, label in EXPIRATION_SOURCES:
            for rec in st.list_records(org["id"], collection):
                raw = rec.get(date_field)
                if not raw:
                    continue
                d = days_until(raw)
                if d is None:
                    continue
                if within_days is not None and d > within_days:
                    continue
                if d < -365:
                    continue
                out.append(
                    {
                        "organization_id": org["id"],
                        "organization": org.get("name") or org["id"],
                        "collection": collection,
                        "id": rec["id"],
                        "title": rec.get("name") or rec.get("common_name") or rec["id"],
                        "label": label,
                        "date": raw,
                        "days": d,
                    }
                )
    out.sort(key=lambda e: e["days"])
    return out


# ---------------------------------------------------------------------------
# organizations
# ---------------------------------------------------------------------------
@bp.get("/organizations")
def organizations():
    st = store()
    orgs = scoped_orgs()
    q = (request.args.get("q") or "").strip().lower()
    if q:
        orgs = [o for o in orgs if q in json.dumps(o, ensure_ascii=False).lower()]
    index = st.index()
    per_org: dict[str, dict[str, int]] = {}
    for entry in index["entries"]:
        bucket = per_org.setdefault(entry["organization_id"], {})
        bucket[entry["collection"]] = bucket.get(entry["collection"], 0) + 1
    return render_template(
        "organizations.html", page="organizations", orgs=orgs, per_org=per_org, q=q
    )


@bp.get("/o/<org_id>")
def org_detail(org_id: str):
    st = store()
    org = require_org_access(org_id)
    tab = request.args.get("tab", "overview")
    counts = {c: len(st.list_records(org_id, c)) for c in RECORD_COLLECTIONS}
    counts["attachments"] = len(st.list_records(org_id, "attachments"))
    data = {
        "configurations": st.list_records(org_id, "configurations"),
        "contacts": st.list_records(org_id, "contacts"),
        "locations": st.list_records(org_id, "locations"),
        "passwords": st.list_records(org_id, "passwords"),
        "domains": st.list_records(org_id, "domains"),
        "ssl_certificates": st.list_records(org_id, "ssl_certificates"),
        "flexible_assets": st.list_records(org_id, "flexible_assets"),
        "documents": st.list_records(org_id, "documents"),
        "attachments": st.list_records(org_id, "attachments"),
        "networks": st.list_records(org_id, "networks"),
        "vendors": st.list_records(org_id, "vendors"),
        "websites": st.list_records(org_id, "websites"),
        "checklists": st.list_records(org_id, "checklists"),
    }
    # The Networks tab reuses the shared record table, which now carries an IPAM
    # column. Without these maps that column renders blank, so build them here
    # with the same rule collection_list uses.
    network_summaries = {}
    network_vlans = {}
    if tab == "networks":
        from .netsync import network_summary
        from .racks import vlan_colour

        for rec in data["networks"]:
            network_summaries[rec["id"]] = network_summary(st, org_id, rec)
            network_vlans[rec["id"]] = vlan_colour(rec.get("vlan_id"), rec.get("name", ""))

    return render_template(
        "org_detail.html",
        page="organizations",
        org=org,
        tab=tab,
        counts=counts,
        data=data,
        network_summaries=network_summaries,
        network_vlans=network_vlans,
        expirations=collect_expirations(st, [org], within_days=180),
        activity=st.activity(limit=25, org_id=org_id),
        fatypes=st.list_fatypes(),
        columns={c: table_columns(c) for c in RECORD_COLLECTIONS},
    )


@bp.route("/organizations/new", methods=["GET", "POST"])
def org_create():
    st = store()
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        if not name:
            flash("Organization name is required.", "error")
            return render_template(
                "org_form.html", page="organizations", org=None, values=request.form,
                modules=_org_form_modules(None)
            ), 400
        org_id = st.unique_org_id(name)
        now = iso()
        meta = {
            "id": org_id,
            "name": name,
            "description": request.form.get("description", ""),
            "url": request.form.get("url", ""),
            "phone_number": request.form.get("phone_number", ""),
            "address_1": request.form.get("address_1", ""),
            "city": request.form.get("city", ""),
            "region": request.form.get("region", ""),
            "postal_code": request.form.get("postal_code", ""),
            "country": request.form.get("country", ""),
            "tags": [t.strip() for t in (request.form.get("tags") or "").split(",") if t.strip()],
            "created_at": now,
            "updated_at": now,
            "created_by": actor(),
            "updated_by": actor(),
        }
        st.save_org(meta)
        st.log_activity(actor(), "create", "organizations", org_id, org_id, name)
        st.build_index()
        flash(f"Organization “{name}” created.", "success")
        return redirect(url_for("views.org_detail", org_id=org_id))
    return _render_org_form(None, {})


@bp.route("/o/<org_id>/edit", methods=["GET", "POST"])
def org_edit_in_context(org_id: str):
    """The org header's Edit button lives inside the /o/ tree."""
    return org_edit(org_id)


@bp.post("/o/<org_id>/delete")
def org_delete_in_context(org_id: str):
    return org_delete(org_id)


@bp.route("/organizations/<org_id>/edit", methods=["GET", "POST"])
def org_edit(org_id: str):
    st = store()
    org = get_org_or_404(org_id)
    if request.method == "POST":
        patch = {
            "name": (request.form.get("name") or org["name"]).strip(),
            "description": request.form.get("description", ""),
            "url": request.form.get("url", ""),
            "phone_number": request.form.get("phone_number", ""),
            "address_1": request.form.get("address_1", ""),
            "city": request.form.get("city", ""),
            "region": request.form.get("region", ""),
            "postal_code": request.form.get("postal_code", ""),
            "country": request.form.get("country", ""),
            "tags": [t.strip() for t in (request.form.get("tags") or "").split(",") if t.strip()],
            "updated_at": iso(),
            "updated_by": actor(),
        }

        # Per-organization module overrides, if the form carried them. "inherit"
        # removes the pin so the org follows the global default again.
        if any(k.startswith("module_") for k in request.form):
            from .modules import MODULE_COLLECTIONS

            overrides: dict[str, bool] = {}
            for collection in MODULE_COLLECTIONS:
                value = (request.form.get(f"module_{collection}") or "inherit").strip()
                if value == "on":
                    overrides[collection] = True
                elif value == "off":
                    overrides[collection] = False
            patch["modules"] = overrides

        st.save_org({**org, **patch})
        st.log_activity(actor(), "update", "organizations", org_id, org_id, patch["name"])
        st.build_index()
        flash("Organization updated.", "success")
        return redirect(url_for("views.org_detail", org_id=org_id))
    return render_template(
        "org_form.html", page="organizations", org=org, values=org,
        modules=_org_form_modules(org),
    )


@bp.post("/organizations/<org_id>/delete")
def org_delete(org_id: str):
    st = store()
    org = get_org_or_404(org_id)
    st.delete_org(org_id, actor())
    st.build_index()
    flash(f"Organization “{org.get('name')}” moved to trash.", "success")
    return redirect(url_for("views.organizations"))


# ---------------------------------------------------------------------------
# generic collection list
# ---------------------------------------------------------------------------
def apply_query(records: list[dict], collection: str) -> tuple[list[dict], dict]:
    q = (request.args.get("q") or "").strip().lower()
    sort = request.args.get("sort") or ""
    direction = request.args.get("dir") or "asc"
    filters = {
        k[2:]: v for k, v in request.args.items() if k.startswith("f_") and v not in ("", None)
    }

    if q:

        def haystack(rec):
            return json.dumps(
                {k: v for k, v in rec.items() if not k.startswith("_")},
                ensure_ascii=False,
                default=str,
            ).lower()

        records = [r for r in records if q in haystack(r)]
    for key, value in filters.items():
        records = [r for r in records if str(r.get(key, "")).lower() == value.lower()]

    if sort:

        def key(r):
            v = r.get(sort, "")
            return (v is None, str(v).lower() if isinstance(v, str) else v)

        records.sort(key=key, reverse=(direction == "desc"))
    else:
        records.sort(
            key=lambda r: str(r.get("name") or r.get("title") or r.get("filename") or "").lower()
        )

    total = len(records)
    page_size = current_app.config["PAGE_SIZE"]
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    start = (page - 1) * page_size
    meta = {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "start": start,
        "end": min(start + page_size, total),
    }
    return records[start : start + page_size], meta


RESERVED_SEGMENTS = {"edit", "delete", "export", "new"}


@bp.get("/o/<org_id>/<collection>")
def collection_list(org_id: str, collection: str):
    if collection not in ORG_COLLECTIONS or collection in RESERVED_SEGMENTS:
        abort(404)
    st = store()
    org = require_org_access(org_id)
    if not _module_enabled(org, collection):
        abort(404)
    all_records = st.list_records(org_id, collection)
    if collection == "documents":
        for rec in all_records:
            rec["_chars"] = len(st.read_doc_body(org_id, rec["id"]))
    records, page_meta = apply_query(all_records, collection)
    meta = COLLECTION_META[collection]

    facet_field = {
        "passwords": "password_folder",
        "documents": "folder",
        "configurations": "configuration_type",
        "ssl_certificates": "status",
        "networks": "network_type",
    }.get(collection)
    facets = {}
    if facet_field:
        for rec in all_records:
            key = rec.get(facet_field) or "(none)"
            facets[key] = facets.get(key, 0) + 1
        facets = dict(sorted(facets.items()))

    # Networks carry an at-a-glance IPAM strip in the table. One subnet lookup per
    # row is fine at a page of 25, and the summaries are keyed by record id so the
    # shared record_table partial can stay generic for every other collection.
    network_summaries = {}
    network_vlans = {}
    if collection == "networks":
        from .netsync import network_summary
        from .racks import vlan_colour

        for rec in records:
            network_summaries[rec["id"]] = network_summary(st, org_id, rec)
            network_vlans[rec["id"]] = vlan_colour(rec.get("vlan_id"), rec.get("name", ""))

    return render_template(
        "collection_list.html",
        page=collection,
        org=org,
        meta=meta,
        collection=collection,
        records=records,
        columns=table_columns(collection),
        page_meta=page_meta,
        facets=facets,
        facet_field=facet_field,
        fatypes=st.list_fatypes(),
        q=request.args.get("q", ""),
        sort=request.args.get("sort", ""),
        direction=request.args.get("dir", "asc"),
        active_filters={k[2:]: v for k, v in request.args.items() if k.startswith("f_")},
        today=utcnow().date().isoformat(),
        network_summaries=network_summaries,
        network_vlans=network_vlans,
    )


# ---------------------------------------------------------------------------
# generic record detail
# ---------------------------------------------------------------------------
@bp.get("/o/<org_id>/<collection>/<rec_id>")
def record_detail(org_id: str, collection: str, rec_id: str):
    if collection not in ORG_COLLECTIONS:
        abort(404)
    st = store()
    org = get_org_or_404(org_id)
    if not _module_enabled(org, collection):
        abort(404)
    rec = get_record_or_404(org_id, collection, rec_id)
    meta = COLLECTION_META[collection]

    extra = []
    if collection == "flexible_assets":
        type_id = rec.get("flexible_asset_type_id")
        try:
            fat = st.get_fatype(type_id) if type_id else None
        except NotFound:
            fat = None
        if fat:
            extra = fat.get("fields", [])
            meta = {
                **meta,
                "label": fat.get("name", "Flexible Assets"),
                "singular": fat.get("name", "Flexible Asset"),
            }

    fields = fields_for(collection, extra)
    body = st.read_doc_body(org_id, rec_id) if collection == "documents" else ""

    from .linking import all_for

    related = all_for(st, org_id, collection, rec_id, rec.get("related_ids") or [])

    if collection == "networks":
        # The Network/IPAM panel lists configurations as "Devices here", with the
        # address and rack the generic Related Items row cannot show. Dropping them
        # from the rail keeps one authoritative list instead of two that disagree;
        # every other linked collection (passwords, documents, racks…) still shows.
        related = [r for r in related if r.get("collection") != "configurations"]

    revs = st.list_revisions(org_id, collection, rec_id)

    # Right-rail data: attachments belonging to this record and credentials
    # linked to it, stacked as Attachments / Embedded Passwords / Related /
    # Revisions stacking.
    rail_attachments = []
    rail_passwords = []
    for att in st.list_records(org_id, "attachments"):
        owners = att.get("related_ids") or []
        if (
            f"{collection}:{rec_id}" in owners
            or att.get("parent_record") == f"{collection}:{rec_id}"
        ):
            rail_attachments.append(att)
    for pwd in st.list_records(org_id, "passwords"):
        pwd_related = pwd.get("related_ids") or []
        if f"{collection}:{rec_id}" in pwd_related or (rec_id in pwd_related):
            rail_passwords.append(pwd)
    if collection == "configurations":
        # credentials that name this configuration get surfaced too
        for pwd in st.list_records(org_id, "passwords"):
            if pwd in rail_passwords:
                continue
            blob = f"{pwd.get('name', '')} {pwd.get('description', '')}".lower()
            if rec.get("name") and str(rec["name"]).lower() in blob:
                rail_passwords.append(pwd)

    if collection == "attachments":
        path = st.attachment_file_path(org_id, rec)
        rec["_exists"] = bool(path)
        rec["_size_human"] = human_size(rec.get("size"))
        rec["_previewable"] = bool(rec.get("mime_type", "").startswith(("image/", "text/")))
        if rec["_previewable"] and path and path.stat().st_size < 2_000_000:
            if rec["mime_type"].startswith("image/"):
                rec["_preview_url"] = url_for(
                    "views.attachment_inline", org_id=org_id, att_id=rec_id
                )
            else:
                try:
                    rec["_text"] = path.read_text(encoding="utf-8", errors="replace")[:20000]
                except OSError:
                    rec["_text"] = ""

    # A rack's own record page gets an inline read-only elevation, so opening
    # the record still answers "what is in this rack?" without the editor.
    rack_elevation = None
    rack_summary = None
    if collection == "racks":
        from .racks import Racks

        try:
            api = Racks(st)
            rack_elevation = api.elevation(org_id, rec_id)
            rack_summary = api.rack_summary(org_id, rec)
        except (NotFound, OSError):
            # a layout file that cannot be read is not a broken record
            rack_elevation = None
            rack_summary = None

    otp_code = None
    if collection == "passwords" and rec.get("otp_secret"):
        try:
            otp_code = pyotp.TOTP(rec["otp_secret"]).now()
        except Exception:
            otp_code = None

    return render_template(
        "record_detail.html",
        page=collection,
        org=org,
        rec=rec,
        meta=meta,
        collection=collection,
        fields=fields,
        body=body,
        body_html=render_markdown(body) if body else "",
        related=related,
        related_groups=related_options(st, org_id, f"{collection}:{rec_id}"),
        revisions=revs,
        otp_code=otp_code,
        fatypes=st.list_fatypes(),
        fields_for=fields_for,
        rail_attachments=rail_attachments,
        rail_passwords=rail_passwords,
        network_panel=_network_panel(st, org_id, rec) if collection == "networks" else None,
        config_network=(
            _config_network_card(st, org_id, rec) if collection == "configurations" else None
        ),
        config_rack=_config_rack_card(st, org_id, rec) if collection == "configurations" else None,
        rack_elevation=rack_elevation,
        rack_summary=rack_summary,
    )


# ---------------------------------------------------------------------------
# create / edit forms
# ---------------------------------------------------------------------------
def config_type_map() -> dict:
    """Configuration Type -> the field names it actually uses (for the form)."""
    return {t["name"]: t["fields"] for t in CONFIGURATION_TYPES}


def _after_save(org_id: str, collection: str, rec: dict) -> None:
    """Cross-collection side effects of a successful save.

    Kept in one place so create and edit cannot drift apart: a configuration
    joins the network its address belongs to, and a network drives its IPAM
    subnet.
    """
    st = store()
    if collection == "configurations":
        from .netsync import sync_config_to_networks

        try:
            sync_config_to_networks(st, org_id, rec, actor())
        except Exception:                    # never fail the save for this
            pass
    elif collection == "networks":
        from .ipam import Ipam
        from .netsync import SyncError, push_network_to_subnet

        try:
            push_network_to_subnet(st, org_id, rec, Ipam(st), actor())
        except SyncError as exc:
            flash(str(exc), "error")
        except Exception:
            pass


def related_options(st, org_id: str, exclude_id: str = "") -> list[dict]:
    """Grouped choices for the Related Items picker.

    A thin alias over :func:`linking.picker_groups` so there is exactly one
    implementation of "what can I link to", and IPAM subnets and racks are
    linkable from every form without changing any call site.
    """
    from .linking import picker_groups

    return picker_groups(st, org_id, exclude=f"{exclude_id}" if ":" in str(exclude_id) else "")


def _config_network_card(st, org_id: str, rec: dict) -> dict:
    """The Network card on a configuration's detail page.

    Two outcomes matter to the reader:

    * the address is inside a documented network, so show that network, its VLAN
      and a jump straight to the address row in IPAM;
    * the address is not inside any network — a documentation gap, not an error.
      The hint offers to create one, prefilled with the address's /24, which is
      the guess that is right most of the time and is always obviously editable.
    """
    from .netsync import network_for_address
    from .racks import vlan_colour

    network = None
    if rec.get("network_id"):
        try:
            network = st.get_record(org_id, "networks", rec["network_id"])
        except NotFound:
            # A network that was deleted leaves a dead id on the configuration;
            # fall through and try the address rather than showing a broken link.
            network = None
    address = str(rec.get("primary_ip") or "").strip()
    if network is None and address:
        network = network_for_address(st, org_id, address)

    subnet = None
    if network:
        from .ipam import Ipam
        from .netsync import subnet_for_network

        subnet = subnet_for_network(Ipam(st), org_id, network)

    suggested = ""
    if network is None and address:
        # "10.10.1.20" -> "10.10.1.0/24", the CIDR people nearly always mean.
        parts = address.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts):
            suggested = ".".join(parts[:3] + ["0"]) + "/24"

    return {
        "network": network,
        "subnet": subnet,
        "address": address,
        "vlan_colour": vlan_colour(
            (network or {}).get("vlan_id") or rec.get("vlan_id"),
            (network or {}).get("name", ""),
        ),
        "suggested_cidr": suggested,
    }


def _config_rack_card(st, org_id: str, rec: dict) -> dict | None:
    """The "Rack & connections" card on a configuration's detail page.

    Everything here is derived from the rack files at render time, so the card is
    never stale: add a cable in the rack editor and this page shows it on the next
    load without the configuration being touched. ``rack_links.rack_context``
    owns that derivation so the settings re-sync can reuse the same logic.
    """
    from . import rack_links

    try:
        context = rack_links.rack_context(st, org_id, rec.get("id"))
    except (NotFound, OSError, ValueError, TypeError):
        return None
    if not context:
        return None

    # A rack or device deleted between visits leaves nothing useful to link to.
    rack = context.get("rack") or {}
    if not rack.get("id"):
        return None

    device = context.get("device") or {}
    summary = None
    try:
        from .racks import Racks

        summary = Racks(st).rack_summary(org_id, rack)
    except (NotFound, OSError):
        summary = None

    return {
        **context,
        "summary_rack": summary,
        "unit": device.get("unit") or rec.get("rack_unit"),
        "height": device.get("height") or rec.get("rack_height") or 1,
        "face": device.get("face") or rec.get("rack_face") or "Front",
    }


def _network_panel(st, org_id: str, rec: dict) -> dict:
    """Everything the Network/IPAM panel on a network's detail page needs.

    Assembled here rather than in the template because the template should not be
    doing three IPAM lookups inside a Jinja `if` — and because the same numbers
    show up in the JSON API, so there is one definition of "how full is this
    subnet".

    The three states the panel distinguishes, in the order it checks them:

    ``on``       IPAM is on and the subnet exists — show utilisation.
    ``missing``  IPAM is on but there is no subnet (usually no CIDR yet).
    ``off``      IPAM is off; offer to turn it on.
    """
    from .netsync import network_devices, network_summary
    from .racks import vlan_colour

    summary = network_summary(st, org_id, rec)
    subnet = summary.get("subnet")
    if not summary.get("ipam_enabled"):
        state = "off"
    elif subnet:
        state = "on"
    else:
        state = "missing"

    devices = network_devices(st, org_id, rec)
    return {
        "state": state,
        "summary": summary,
        "subnet": subnet,
        "devices": devices,
        "vlan_colour": vlan_colour(rec.get("vlan_id"), rec.get("name", "")),
        "has_cidr": bool(str(rec.get("subnet") or "").strip()),
    }


def _form_value(field, form):
    kind = field.kind
    if kind == "bool" or kind == "switch":
        return coerce_bool(form.get(field.name))
    if kind == "tags":
        return [t.strip() for t in (form.get(field.name) or "").split(",") if t.strip()]
    if kind == "number":
        raw = (form.get(field.name) or "").strip()
        if not raw:
            return ""
        try:
            # Return an int when the value is whole. A VLAN of "77.0" is the
            # kind of thing that leaks into every comparison downstream.
            number = float(raw)
        except ValueError:
            return ""
        return int(number) if number.is_integer() else number
    if kind == "checklist":
        labels = form.getlist(f"{field.name}__label")
        done = set(form.getlist(f"{field.name}__done"))
        return [
            {"label": text, "done": str(i) in done} for i, text in enumerate(labels) if text.strip()
        ]
    return form.get(field.name, "")


@bp.route("/o/<org_id>/<collection>/new", methods=["GET", "POST"])
def record_create(org_id: str, collection: str):
    if collection not in RECORD_COLLECTIONS:
        abort(404)
    st = store()
    org = require_org_access(org_id)
    if not _module_enabled(org, collection):
        abort(404)
    meta = COLLECTION_META[collection]
    fatypes = st.list_fatypes()

    type_id = request.args.get("type") or request.values.get("flexible_asset_type") or ""
    fat = None
    if collection == "flexible_assets" and type_id:
        try:
            fat = st.get_fatype(type_id)
            meta = {
                **meta,
                "singular": fat.get("name", "Flexible Asset"),
                "label": fat.get("name", "Flexible Assets"),
            }
        except NotFound:
            fat = None

    fields = fields_for(collection, (fat or {}).get("fields", []))

    if request.method == "POST":
        payload = {"name": ""}
        for fd in fields:
            payload[fd.name] = _form_value(fd, request.form)
        from .linking import dedupe as _dedupe

        payload["related_ids"] = _dedupe(request.form.getlist("related_ids"))
        if collection == "flexible_assets":
            payload["flexible_asset_type_id"] = type_id
            payload["flexible_asset_type_name"] = (fat or {}).get("name", "")
        if collection == "attachments":
            payload.pop("name", None)
        rec = st.create_record(org_id, collection, payload, actor())

        if collection == "documents":
            st.write_doc_body(org_id, rec["id"], request.form.get("body", ""))
        if collection == "attachments":
            return _handle_upload(org_id, rec, request, redirect_after=True)
        _after_save(org_id, collection, rec)

        st.build_index()
        flash(f"{meta['singular']} created.", "success")
        return redirect(
            url_for("views.record_detail", org_id=org_id, collection=collection, rec_id=rec["id"])
        )

    # Prefill from the query string when it names a real field. This is how the
    # "Document this network" hint on an unlinked configuration arrives with its
    # CIDR already typed, instead of dropping the reader into a blank form and
    # asking them to retype the address they just came from.
    prefill = {
        name: request.args[name]
        for name in request.args
        if any(fd.name == name for fd in fields)
    }
    return render_template(
        "record_form.html",
        page=collection,
        org=org,
        meta=meta,
        collection=collection,
        fields=fields,
        rec=None,
        values=prefill,
        fatypes=fatypes,
        fat=fat,
        type_id=type_id,
        body="",
        field_defs=fields,
        related_groups=related_options(st, org_id),
        selected_related=[],
        config_type_map=config_type_map(),
    )


@bp.route("/o/<org_id>/<collection>/<rec_id>/edit", methods=["GET", "POST"])
def record_edit(org_id: str, collection: str, rec_id: str):
    if collection not in RECORD_COLLECTIONS:
        abort(404)
    st = store()
    org = require_org_access(org_id)
    if not _module_enabled(org, collection):
        abort(404)
    rec = get_record_or_404(org_id, collection, rec_id)
    meta = COLLECTION_META[collection]
    fat = None
    extra = []
    if collection == "flexible_assets":
        try:
            fat = st.get_fatype(rec.get("flexible_asset_type_id", ""))
            extra = fat.get("fields", [])
            meta = {
                **meta,
                "singular": fat.get("name", "Flexible Asset"),
                "label": fat.get("name", "Flexible Assets"),
            }
        except NotFound:
            pass
    fields = fields_for(collection, extra)
    body = st.read_doc_body(org_id, rec_id) if collection == "documents" else ""

    if request.method == "POST":
        patch = {}
        for fd in fields:
            patch[fd.name] = _form_value(fd, request.form)
        from .linking import dedupe as _dedupe

        patch["related_ids"] = _dedupe(request.form.getlist("related_ids"))
        if collection == "attachments":
            patch.pop("filename", None)
        updated = st.update_record(org_id, collection, rec_id, patch, actor())
        if collection == "documents":
            st.write_doc_body(org_id, rec_id, request.form.get("body", ""))
        _after_save(org_id, collection, updated)
        st.build_index()
        flash(f"{meta['singular']} saved.", "success")
        return redirect(
            url_for("views.record_detail", org_id=org_id, collection=collection, rec_id=rec_id)
        )

    return render_template(
        "record_form.html",
        page=collection,
        org=org,
        meta=meta,
        collection=collection,
        fields=fields,
        rec=rec,
        values=rec,
        fatypes=st.list_fatypes(),
        fat=fat,
        type_id=rec.get("flexible_asset_type_id", ""),
        body=body,
        field_defs=fields,
        related_groups=related_options(st, org_id, rec_id),
        selected_related=rec.get("related_ids") or [],
        config_type_map=config_type_map(),
    )


@bp.post("/o/<org_id>/checklists/<rec_id>/step")
def checklist_toggle(org_id: str, rec_id: str):
    """Tick or untick one step of a checklist without leaving the page.

    Returns JSON so the page can update in place; the record's revision history
    still records the change, because this goes through the normal update path.
    """
    org = require_org_access(org_id)
    if not _module_enabled(org, "checklists"):
        abort(404)

    st = store()
    rec = get_record_or_404(org_id, "checklists", rec_id)
    steps = list(rec.get("steps") or [])

    try:
        index = int(request.values.get("index", ""))
    except (TypeError, ValueError):
        index = -1
    if index < 0 or index >= len(steps):
        return jsonify({"ok": False, "error": "That step no longer exists."}), 404

    done = str(request.values.get("done", "")).strip().lower() in {"1", "true", "on", "yes"}
    # Rebuild the list so the stored record keeps plain dataclass-shaped dicts.
    updated = [
        {"label": str(step.get("label") or ""), "done": done if i == index else bool(step.get("done"))}
        for i, step in enumerate(steps)
    ]
    st.update_record(org_id, "checklists", rec_id, {"steps": updated}, actor())
    st.build_index()

    completed = sum(1 for step in updated if step["done"])
    total = len(updated)
    return jsonify(
        {
            "ok": True,
            "done": done,
            "completed": completed,
            "total": total,
            "percent": round(completed / total * 100, 1) if total else 0.0,
        }
    )


@bp.post("/o/<org_id>/<collection>/<rec_id>/related")
def related_add(org_id: str, collection: str, rec_id: str):
    """Append links from the record's own page, without a trip to the editor.

    Additive on purpose: confirming the picker on a detail page must never drop
    the links somebody else already made from the other side.
    """
    if collection not in ORG_COLLECTIONS:
        abort(404)
    st = store()
    get_org_or_404(org_id)
    rec = get_record_or_404(org_id, collection, rec_id)

    from .linking import dedupe, make_ref, resolve

    incoming = dedupe(request.form.getlist("related_ids"))
    if not incoming:
        flash("Nothing selected, so nothing changed.", "info")
        return redirect(url_for("views.record_detail", org_id=org_id,
                                collection=collection, rec_id=rec_id))

    merged = dedupe(list(rec.get("related_ids") or []) + incoming)
    added = [ref for ref in merged if ref not in (rec.get("related_ids") or [])]
    if not added:
        flash("Those items are already linked.", "info")
        return redirect(url_for("views.record_detail", org_id=org_id,
                                collection=collection, rec_id=rec_id))

    st.update_record(org_id, collection, rec_id, {"related_ids": merged}, actor())
    st.build_index()
    flash(f"Linked {len(added)} item{'' if len(added) == 1 else 's'}.", "success")
    return redirect(url_for("views.record_detail", org_id=org_id,
                            collection=collection, rec_id=rec_id))


@bp.post("/o/<org_id>/<collection>/<rec_id>/related/remove")
def related_remove(org_id: str, collection: str, rec_id: str):
    """Unlink one ref from this side of the relation."""
    if collection not in ORG_COLLECTIONS:
        abort(404)
    st = store()
    get_org_or_404(org_id)
    rec = get_record_or_404(org_id, collection, rec_id)

    ref = (request.form.get("ref") or "").strip()
    current = list(rec.get("related_ids") or [])
    if not ref or ref not in current:
        flash("That link was not on this record, so nothing changed.", "info")
        return redirect(url_for("views.record_detail", org_id=org_id,
                                collection=collection, rec_id=rec_id))

    st.update_record(org_id, collection, rec_id,
                     {"related_ids": [r for r in current if r != ref]}, actor())
    st.build_index()
    flash("Unlinked.", "success")
    return redirect(url_for("views.record_detail", org_id=org_id,
                            collection=collection, rec_id=rec_id))


@bp.post("/o/<org_id>/<collection>/<rec_id>/delete")
def record_delete(org_id: str, collection: str, rec_id: str):
    if collection not in ORG_COLLECTIONS:
        abort(404)
    st = store()
    meta = COLLECTION_META[collection]
    st.delete_record(org_id, collection, rec_id, actor())
    st.build_index()
    flash(f"{meta['singular']} moved to trash.", "success")
    return redirect(url_for("views.collection_list", org_id=org_id, collection=collection))


# ---------------------------------------------------------------------------
# attachments
# ---------------------------------------------------------------------------
def _handle_upload(org_id: str, rec: dict, req, redirect_after: bool = False):
    st = store()
    files = req.files.getlist("file") or req.files.getlist("files")
    if not files or not any(f and f.filename for f in files):
        if redirect_after:
            st.delete_record(org_id, "attachments", rec["id"], actor(), hard=True)
            flash("No file selected.", "error")
            return redirect(
                url_for("views.collection_list", org_id=org_id, collection="attachments")
            )
        return {"error": "no file"}, 400

    # Drop the placeholder record when nothing usable was sent.
    usable = [f for f in files if f and f.filename]
    if not usable:
        st.delete_record(org_id, "attachments", rec["id"], actor(), hard=True)
        flash("No file selected.", "error")
        return redirect(url_for("views.collection_list", org_id=org_id, collection="attachments"))

    created = []
    for index, f in enumerate(usable):
        filename = safe_filename(f.filename)
        data = f.read()
        if index == 0:
            target = rec  # reuse the placeholder
        else:
            target = st.create_record(
                org_id,
                "attachments",
                {
                    "filename": filename,
                    "description": rec.get("description", ""),
                    "tags": rec.get("tags", []),
                },
                actor(),
            )
        stored = st.store_attachment_bytes(org_id, target["id"], filename, data)
        st.update_record(
            org_id,
            "attachments",
            target["id"],
            {
                "filename": filename,
                "stored_name": stored,
                "size": len(data),
                "mime_type": f.mimetype
                or mimetypes.guess_type(filename)[0]
                or "application/octet-stream",
                "extension": ("." + filename.rsplit(".", 1)[1].lower()) if "." in filename else "",
            },
            actor(),
        )
        created.append(target["id"])

    st.build_index()
    flash(f"{len(created)} file{'s' if len(created) != 1 else ''} uploaded.", "success")
    if redirect_after:
        return redirect(
            url_for(
                "views.record_detail", org_id=org_id, collection="attachments", rec_id=created[0]
            )
        )
    return redirect(url_for("views.collection_list", org_id=org_id, collection="attachments"))


@bp.route("/o/<org_id>/attachments/upload", methods=["POST"])
def attachment_upload(org_id: str):
    st = store()
    get_org_or_404(org_id)
    rec = st.create_record(
        org_id,
        "attachments",
        {
            "filename": "upload",
            "description": request.form.get("description", ""),
            "tags": [t.strip() for t in (request.form.get("tags") or "").split(",") if t.strip()],
        },
        actor(),
    )
    return _handle_upload(org_id, rec, request, redirect_after=True)


@bp.get("/o/<org_id>/attachments/<att_id>/download")
def attachment_download(org_id: str, att_id: str):
    st = store()
    att = get_record_or_404(org_id, "attachments", att_id)
    path = st.attachment_file_path(org_id, att)
    if not path:
        abort(404)
    st.log_activity(actor(), "download", "attachments", att_id, org_id, att.get("filename", ""))
    return send_file(
        path,
        as_attachment=True,
        download_name=att.get("filename") or path.name,
        mimetype=att.get("mime_type") or "application/octet-stream",
    )


@bp.get("/o/<org_id>/attachments/<att_id>/raw")
def attachment_inline(org_id: str, att_id: str):
    st = store()
    att = get_record_or_404(org_id, "attachments", att_id)
    path = st.attachment_file_path(org_id, att)
    if not path:
        abort(404)
    return send_file(
        path,
        mimetype=att.get("mime_type") or "application/octet-stream",
        download_name=att.get("filename") or path.name,
    )


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------
@bp.get("/o/<org_id>/documents/<doc_id>/raw")
def document_raw(org_id: str, doc_id: str):
    st = store()
    doc = get_record_or_404(org_id, "documents", doc_id)
    body = st.read_doc_body(org_id, doc_id)
    buf = io.BytesIO(body.encode("utf-8"))
    name = f"{slugify(doc.get('name') or doc_id)}.md"
    return send_file(
        buf, as_attachment=True, download_name=name, mimetype="text/markdown; charset=utf-8"
    )


@bp.post("/o/<org_id>/documents/<doc_id>/restore/<stamp>")
def document_restore(org_id: str, doc_id: str, stamp: str):
    st = store()
    rev = st.read_revision(org_id, "documents", doc_id, stamp)
    st.update_record(
        org_id, "documents", doc_id, {"name": rev.get("name") or rev.get("title")}, actor()
    )
    st.write_doc_body(org_id, doc_id, rev.get("_body", ""))
    st.build_index()
    flash("Revision restored.", "success")
    return redirect(
        url_for("views.record_detail", org_id=org_id, collection="documents", rec_id=doc_id)
    )


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------
@bp.get("/search")
def search():
    st = store()
    q = (request.args.get("q") or "").strip()
    scope = request.args.get("org") or ""
    results: list[dict] = []
    if q:
        needle = q.lower()
        for entry in st.index()["entries"]:
            if scope and entry["organization_id"] != scope:
                continue
            hay = " ".join(
                str(entry.get(k, "")) for k in ("title", "subtitle", "organization", "search_text")
            )
            if needle in hay.lower():
                score = 0
                if needle in str(entry["title"]).lower():
                    score += 10
                if str(entry["title"]).lower().startswith(needle):
                    score += 5
                entry["_score"] = score
                entry["_snippet"] = ""
                if entry.get("search_text"):
                    entry["_snippet"] = snippet(entry["search_text"], needle)
                results.append(entry)
        results.sort(key=lambda e: (-e["_score"], e["title"].lower()))
    grouped: dict[str, list[dict]] = {}
    for r in results:
        grouped.setdefault(r["collection"], []).append(r)
    return render_template(
        "search.html",
        page="search",
        q=q,
        scope=scope,
        results=results,
        grouped=grouped,
        total=len(results),
    )


@bp.get("/api/search")
def api_search():
    st = store()
    q = (request.args.get("q") or "").strip().lower()
    scope = request.args.get("org") or ""
    if not q:
        return jsonify({"results": []})
    out = []
    for entry in st.index()["entries"]:
        if scope and entry["organization_id"] != scope:
            continue
        hay = " ".join(
            str(entry.get(k, "")) for k in ("title", "subtitle", "organization", "search_text")
        ).lower()
        if q in hay:
            out.append(
                {
                    "title": entry["title"],
                    "collection": entry["collection"],
                    "organization": entry["organization"],
                    "label": COLLECTION_META.get(entry["collection"], {}).get(
                        "label", entry["collection"]
                    ),
                    "url": entry["url"],
                }
            )
    out.sort(key=lambda e: (not str(e["title"]).lower().startswith(q), e["title"].lower()))
    return jsonify({"results": out[:40]})


# ---------------------------------------------------------------------------
# settings / flexible asset types / activity / trash
# ---------------------------------------------------------------------------
def _net_gaps(st, settings_store) -> dict:
    """Documentation gaps across the organizations Settings is allowed to see.

    Settings is reached before any organization is chosen, so it mirrors the
    scoping rule the navigation uses: single-org vaults report on the primary
    organization only, everything else reports on every visible organization.
    """
    from .netsync import documentation_gaps_for_orgs

    orgs = scoped_orgs()
    if settings_store.is_single_org():
        primary = resolve_primary_org(orgs, settings_store)
        orgs = [primary] if primary else []
    try:
        return documentation_gaps_for_orgs(st, orgs)
    except Exception:                       # a broken vault must not break Settings
        return {
            "subnets_without_network": [],
            "networks_without_subnet": [],
            "orphan_count": 0,
            "missing_count": 0,
            "total": 0,
            "subnet_count": 0,
        }


@bp.get("/settings")
def settings():
    from .accounts import user_store
    from .settings_store import (
        DEFAULT_PALETTE_DARK,
        DEFAULT_PALETTE_LIGHT,
        PALETTE_FIELDS,
        PRESET_PALETTES,
    )

    st = store()
    settings_store = current_app.extensions["settings"]
    appearance = settings_store.appearance()
    active = settings_store.active_palette()

    # Modules panel: every optional section, its global state, and whether the
    # organization in view has overridden it.
    from .modules import OPTIONAL_MODULES, defaults as _module_defaults, overrides_for

    orgs_for_modules = scoped_orgs()
    focus_org = orgs_for_modules[0] if orgs_for_modules else None
    globals_ = _module_defaults(settings_store)
    overrides_ = overrides_for(focus_org)
    modules = [
        {
            **m,
            "enabled": globals_.get(m["collection"], True),
            "overridden": m["collection"] in overrides_,
        }
        for m in OPTIONAL_MODULES
    ]

    # Show the user's own custom palette in the editor; pre-fill it from the
    # active palette the first time so "custom" starts somewhere sensible.
    custom = appearance.get("palette") or {}
    custom_palette = {
        "light": {**DEFAULT_PALETTE_LIGHT, **(custom.get("light") or active["light"])},
        "dark": {**DEFAULT_PALETTE_DARK, **(custom.get("dark") or active["dark"])},
    }

    try:
        local_accounts = user_store().count()
    except Exception:
        local_accounts = 0

    return render_template(
        "settings.html",
        page="settings",
        fatypes=st.list_fatypes(),
        index=st.index(),
        config=current_app.config,
        data_dir=str(st.root),
        branding=settings_store.branding(),
        appearance=appearance,
        presets=PRESET_PALETTES,
        palette_fields=PALETTE_FIELDS,
        custom_palette=custom_palette,
        org_scope=settings_store.org_scope(),
        single_org=settings_store.is_single_org(),
        accounts_enabled=settings_store.accounts_enabled(),
        multi_tenant=settings_store.accounts_enabled(),
        primary_org=resolve_primary_org(st.list_orgs(), settings_store),
        orgs=st.list_orgs(),
        user_count=local_accounts,
        # Drift counts for the Networks & IPAM card: a re-sync button without
        # numbers beside it is a button nobody can decide whether to press.
        net_gaps=_net_gaps(st, settings_store),
        modules=modules,
    )


# ---------------------------------------------------------------------------
# settings: which optional modules exist
# ---------------------------------------------------------------------------
@bp.post("/settings/modules")
def settings_modules():
    """Save the global on/off switch for each optional collection.

    Unchecked boxes are simply absent from a form post, so every module is
    written explicitly rather than only the ones that changed — otherwise
    unchecking could never be recorded.
    """
    settings_store = current_app.extensions["settings"]
    from .modules import MODULE_COLLECTIONS

    patch = {"modules": {}}
    for collection in MODULE_COLLECTIONS:
        patch["modules"][collection] = request.form.get(collection) == "1"

    settings_store.save(patch)
    current_app.extensions["store"].log_activity(
        actor(), "update", "settings", "modules", None, "modules updated"
    )

    enabled_count = sum(1 for v in patch["modules"].values() if v)
    flash(
        f"Modules saved — {enabled_count} of {len(MODULE_COLLECTIONS)} optional sections on.",
        "success",
    )
    return redirect(url_for("views.settings") + "#panel-modules")


@bp.post("/o/<org_id>/modules")
def org_modules(org_id: str):
    """Save one organization's module overrides.

    A submitted value of "inherit" clears the override so the org follows the
    global setting again; "on"/"off" pins it either way.
    """
    st = store()
    org = require_org_access(org_id)
    from .modules import MODULE_COLLECTIONS

    overrides: dict[str, bool] = {}
    for collection in MODULE_COLLECTIONS:
        value = (request.form.get(f"module_{collection}") or "inherit").strip()
        if value == "on":
            overrides[collection] = True
        elif value == "off":
            overrides[collection] = False
        # "inherit" leaves the key out entirely

    st.update_record(org_id, "organizations", org_id, {"modules": overrides}, actor())
    st.build_index()
    flash(
        f"Module overrides saved for {org.get('name') or org_id} "
        f"({len(overrides)} pinned, the rest follow the global defaults).",
        "success",
    )
    return redirect(url_for("views.org_edit_in_context", org_id=org_id))


# ---------------------------------------------------------------------------
# settings: branding
# ---------------------------------------------------------------------------
LOGO_MAX_BYTES = 1024 * 1024
LOGO_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/gif": ".gif",
}


def _logo_dir():
    return store().root / "instance"


def _clear_logos() -> None:
    folder = _logo_dir()
    if folder.exists():
        for path in folder.glob("logo.*"):
            path.unlink(missing_ok=True)


@bp.post("/settings/branding")
def settings_branding():
    settings_store = current_app.extensions["settings"]
    patch = {
        "app_name": (request.form.get("app_name") or "").strip() or "Documentation",
        "tagline": (request.form.get("tagline") or "").strip(),
        "logo_text": (request.form.get("logo_text") or "IT").strip()[:4] or "IT",
        "accent_shape": request.form.get("accent_shape") or "rounded",
    }

    if request.form.get("remove_logo") == "1":
        _clear_logos()
        patch["logo_url"] = ""

    upload = request.files.get("logo")
    if upload and upload.filename:
        mime = (upload.mimetype or "").lower()
        if mime not in LOGO_TYPES:
            flash("Logo must be a PNG, JPEG, WEBP, GIF or SVG image.", "error")
            return redirect(url_for("views.settings"))
        data = upload.read(LOGO_MAX_BYTES + 1)
        if len(data) > LOGO_MAX_BYTES:
            flash("Logo is larger than 1 MB.", "error")
            return redirect(url_for("views.settings"))
        _clear_logos()
        folder = _logo_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"logo{LOGO_TYPES[mime]}").write_bytes(data)
        patch["logo_url"] = f"logo{LOGO_TYPES[mime]}"

    settings_store.save({"branding": patch})
    # keep the running process in sync with the new name
    current_app.config["APP_NAME"] = patch["app_name"]
    current_app.config["APP_NAME"] = patch["app_name"]
    flash("Branding saved.", "success")
    return redirect(url_for("views.settings"))


# ---------------------------------------------------------------------------
# settings: appearance / palettes
# ---------------------------------------------------------------------------
@bp.post("/settings/appearance")
def settings_appearance():
    from .settings_store import (
        DEFAULT_PALETTE_DARK,
        DEFAULT_PALETTE_LIGHT,
        normalise_hex,
    )

    settings_store = current_app.extensions["settings"]

    if request.form.get("reset") == "1":
        settings_store.save(
            {
                "appearance": {
                    "active_palette": "itglue",
                    "palette": {
                        "light": dict(DEFAULT_PALETTE_LIGHT),
                        "dark": dict(DEFAULT_PALETTE_DARK),
                    },
                }
            }
        )
        flash("Palette reset to the shipped default.", "success")
        return redirect(url_for("views.settings"))

    palette = {"light": {}, "dark": {}}
    for mode in ("light", "dark"):
        for key in ("accent", "sidebar", "accent_alt", "surface", "bg", "text"):
            raw = request.form.get(f"palette_{mode}_{key}")
            fallback = (DEFAULT_PALETTE_LIGHT if mode == "light" else DEFAULT_PALETTE_DARK)[key]
            palette[mode][key] = normalise_hex(raw, fallback)

    settings_store.save(
        {
            "appearance": {
                "active_palette": request.form.get("active_palette") or "itglue",
                "palette": palette,
                "default_theme": request.form.get("default_theme") or "light",
                "show_theme_toggle": request.form.get("show_theme_toggle") == "1",
            }
        }
    )
    flash("Appearance saved.", "success")
    return redirect(url_for("views.settings"))


# ---------------------------------------------------------------------------
# settings: access mode
# ---------------------------------------------------------------------------
@bp.post("/settings/access")
def settings_access():
    """Two independent switches: vault shape (org scope) and local accounts."""
    settings_store = current_app.extensions["settings"]

    scope = request.form.get("org_scope")
    accounts = request.form.get("accounts_enabled") == "1"

    patch = {"access": {}}
    if scope in ("single", "multi"):
        patch["access"]["org_scope"] = scope
    patch["access"]["accounts_enabled"] = accounts
    chosen = request.form.get("primary_org_id")
    if chosen is not None:
        patch["access"]["primary_org_id"] = chosen

    settings_store.save(patch)

    if scope == "single":
        orgs = store().list_orgs()
        flash(
            "Single-organization mode is on: the Organizations list and client "
            "tree are hidden and the vault shows one organization's records "
            "directly."
            + (f" Using “{orgs[0].get('name')}”." if orgs else " Create an organization first."),
            "success",
        )
    elif scope == "multi":
        flash(
            "Multi-organization mode is on: organizations and the client tree "
            "are back in the sidebar.",
            "success",
        )
    else:
        flash("Access settings saved.", "success")

    if not accounts:
        flash("Local accounts are off — sign in with the single shared password.", "info")
    return redirect(url_for("views.settings"))


@bp.post("/settings/reindex")
def settings_reindex():
    st = store()
    payload = st.build_index()
    flash(f"Search index rebuilt · {payload['count']} records indexed.", "success")
    return redirect(url_for("views.settings"))


@bp.route("/settings/flexible-asset-types/new", methods=["GET", "POST"])
def fatype_create():
    if request.method == "POST":
        return _save_fatype(None)
    return render_template("fatype_form.html", page="settings", fat=None, values={})


@bp.route("/settings/flexible-asset-types/<type_id>/edit", methods=["GET", "POST"])
def fatype_edit(type_id: str):
    st = store()
    try:
        fat = st.get_fatype(type_id)
    except NotFound:
        abort(404)
    if request.method == "POST":
        return _save_fatype(type_id)
    return render_template("fatype_form.html", page="settings", fat=fat, values=fat)


def _save_fatype(type_id: str | None):
    st = store()
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Name is required.", "error")
        return redirect(request.url)
    labels = request.form.getlist("field_label")
    kinds = request.form.getlist("field_kind")
    in_tables = set(request.form.getlist("field_table"))
    fields = []
    for i, raw_label in enumerate(labels):
        label = raw_label.strip()
        if not label:
            continue
        key = slugify(label, f"field{i}").replace("-", "_")
        fields.append(
            {
                "name": key,
                "label": label,
                "kind": kinds[i] if i < len(kinds) else "text",
                "in_table": str(i) in in_tables,
                "width": "full" if kinds[i] in ("textarea", "markdown") else "half",
                "options": [],
            }
        )
    payload = {
        "id": type_id or new_id("flexible_asset_types"),
        "name": name,
        "icon": request.form.get("icon") or "layers",
        "description": request.form.get("description", ""),
        "fields": fields,
    }
    st.save_fatype(payload)
    store().build_index()
    flash(f"Flexible asset type “{name}” saved.", "success")
    return redirect(url_for("views.settings"))


@bp.post("/settings/flexible-asset-types/<type_id>/delete")
def fatype_delete(type_id: str):
    store().delete_fatype(type_id)
    store().build_index()
    flash("Flexible asset type deleted.", "success")
    return redirect(url_for("views.settings"))


@bp.get("/activity")
def activity():
    st = store()
    org_filter = request.args.get("org") or ""
    entries = st.activity(limit=300, org_id=org_filter or None)
    return render_template("activity.html", page="activity", entries=entries, org_filter=org_filter)


@bp.get("/trash")
def trash():
    st = store()
    root = st.root / "trash"
    items = []
    if root.exists():
        for child in sorted(root.iterdir(), reverse=True):
            if not child.is_dir():
                continue
            _stamp, _, rest = child.name.partition("-")
            collection, _, rec_id = rest.partition("-")
            meta = {}
            for f in child.glob("*.json"):
                if (
                    f.name == "organization.json"
                    or f.stem == rec_id
                    or collection == "organization"
                ):
                    meta = json.loads(f.read_text(encoding="utf-8") or "{}")
                    break
            items.append(
                {
                    "name": child.name,
                    "collection": collection,
                    "id": rec_id,
                    "title": meta.get("name")
                    or meta.get("filename")
                    or meta.get("title")
                    or rec_id,
                    "deleted_at": (meta.get("updated_at") or ""),
                    "files": [p.name for p in child.iterdir()],
                }
            )
    return render_template("trash.html", page="trash", items=items)


@bp.get("/o/<org_id>/export")
def export_org(org_id: str):
    """Download the whole organization as a self-describing JSON bundle."""
    st = store()
    org = get_org_or_404(org_id)
    bundle = {"organization": org, "exported_at": iso(), "collections": {}}
    for coll in ORG_COLLECTIONS:
        recs = st.list_records(org_id, coll)
        if coll == "documents":
            for r in recs:
                r["body_markdown"] = st.read_doc_body(org_id, r["id"])
        bundle["collections"][coll] = recs
    data = json.dumps(bundle, indent=2, ensure_ascii=False, default=str)
    buf = io.BytesIO(data.encode("utf-8"))
    return send_file(
        buf, as_attachment=True, download_name=f"{org_id}-export.json", mimetype="application/json"
    )


# ---------------------------------------------------------------------------
# misc
# ---------------------------------------------------------------------------
@bp.get("/healthz")
def healthz():
    return jsonify(
        {
            "ok": True,
            "version": current_app.config["APP_VERSION"],
            # true only when the instance was started with an explicitly disposable
            # data directory (start_test_server.py sets this). Tools that WRITE to
            # the app use it to refuse to run against a real vault.
            "ephemeral": bool(current_app.config.get("EPHEMERAL_VAULT", False)),
        }
    )


@bp.get("/quick")
def quick_create():
    st = store()
    return render_template(
        "quick.html", page="quick", orgs=scoped_orgs(), fatypes=st.list_fatypes()
    )


@bp.get("/passwords")
def passwords_all():
    """Every credential across every organization, in one table.

    This is the half of the old "Password vault" that was actually useful: a
    single place to search when you know the name but not which client it
    belongs to. It reads the same ``passwords`` records the per-organization
    section does — it is a view, not a second store.
    """
    st = store()
    orgs = scoped_orgs()
    scope = request.args.get("org") or ""
    rows = []
    for org in orgs:
        if scope and org["id"] != scope:
            continue
        for rec in st.list_records(org["id"], "passwords"):
            rows.append({**rec, "_org_name": org.get("name") or org["id"]})
    rows.sort(
        key=lambda r: (
            str(r.get("password_folder") or "").lower(),
            str(r.get("name") or "").lower(),
        )
    )
    return render_template(
        "vault.html",
        page="passwords",
        rows=rows,
        orgs=orgs,
        scope=scope,
        q=(request.args.get("q") or ""),
    )


@bp.get("/passwords/vault")
def password_vault():
    """Keep the old vault URL working, but land on the real Passwords page.

    There used to be two sections — *Passwords* (per organization) and
    *Password vault* (the same records flattened across organizations) — which
    meant two nav entries, two tables and no way to tell them apart. There is one
    section now. This route survives so bookmarks, the command palette and old
    links still arrive somewhere useful.
    """
    orgs = scoped_orgs()
    scope = request.args.get("org") or ""
    settings_store = current_app.extensions["settings"]

    query = ""
    if request.args.get("q"):
        query = "?q=" + request.args["q"]
    if scope:
        return redirect(f"/o/{scope}/passwords{query}")
    if settings_store.is_single_org():
        primary = resolve_primary_org(orgs, settings_store)
        if primary:
            return redirect(f"/o/{primary['id']}/passwords{query}")
    return redirect("/passwords" + query)


# ---------------------------------------------------------------------------
# small JSON helpers used by the UI
# ---------------------------------------------------------------------------
@bp.post("/api/markdown")
def api_markdown():
    payload = request.get_json(silent=True) or {}
    return jsonify({"html": render_markdown(payload.get("text", ""))})


@bp.get("/api/otp")
def api_otp():
    secret = request.args.get("secret", "").replace(" ", "")
    if not secret:
        return jsonify({"code": ""}), 400
    try:
        return jsonify({"code": pyotp.TOTP(secret).now()})
    except Exception:
        return jsonify({"code": ""}), 400


@bp.post("/prefs/theme")
def pref_theme():
    from flask import session

    payload = request.get_json(silent=True) or {}
    theme = payload.get("theme")
    if theme in ("light", "dark"):
        session["theme"] = theme
    return jsonify({"theme": session.get("theme", "light")})


# ---------------------------------------------------------------------------
# global cross-organization listings (sidebar "Global" section)
# ---------------------------------------------------------------------------


@bp.get("/g/<collection>")
def global_collection(collection: str):
    if collection not in GLOBAL_COLLECTIONS:
        abort(404)
    st = store()
    orgs = scoped_orgs()
    org_names = {o["id"]: o.get("name") or o["id"] for o in orgs}
    org_filter = request.args.get("org") or ""

    records: list[dict] = []
    per_org: dict[str, int] = {}
    for org in orgs:
        recs = st.list_records(org["id"], collection)
        if collection == "documents":
            for rec in recs:
                rec["_chars"] = len(st.read_doc_body(org["id"], rec["id"]))
        per_org[org["id"]] = len(recs)
        if org_filter and org["id"] != org_filter:
            continue
        records.extend(recs)

    records, page_meta = apply_query(records, collection)

    settings_obj = current_app.extensions["settings"]
    return render_template(
        "global_list.html",
        page=collection,
        meta=COLLECTION_META[collection],
        single_org=settings_obj.is_single_org(),
        primary_org=resolve_primary_org(orgs, settings_obj),
        collection=collection,
        rows=records,
        columns=table_columns(collection),
        page_meta=page_meta,
        orgs=orgs,
        per_org=per_org,
        org_names=org_names,
        org_filter=org_filter,
        q=request.args.get("q", ""),
        sort=request.args.get("sort", ""),
        direction=request.args.get("dir", "asc"),
    )


@bp.post("/o/<org_id>/<collection>/<rec_id>/attach")
def rail_upload(org_id: str, collection: str, rec_id: str):
    """Dropzone in the record right rail: upload files linked to this record."""
    st = store()
    rec = get_record_or_404(org_id, collection, rec_id)
    files = [f for f in request.files.getlist("file") if f and f.filename]
    if not files:
        flash("No file selected.", "error")
        return redirect(
            url_for("views.record_detail", org_id=org_id, collection=collection, rec_id=rec_id)
        )

    link = f"{collection}:{rec_id}"
    created = []
    for f in files:
        filename = safe_filename(f.filename)
        data = f.read()
        att = st.create_record(
            org_id,
            "attachments",
            {"filename": filename, "description": f"Attached to {rec.get('name') or rec_id}"},
            actor(),
        )
        stored = st.store_attachment_bytes(org_id, att["id"], filename, data)
        st.update_record(
            org_id,
            "attachments",
            att["id"],
            {
                "filename": filename,
                "stored_name": stored,
                "size": len(data),
                "mime_type": f.mimetype
                or mimetypes.guess_type(filename)[0]
                or "application/octet-stream",
                "extension": ("." + filename.rsplit(".", 1)[1].lower()) if "." in filename else "",
                "related_ids": [link],
                "parent_record": link,
            },
            actor(),
        )
        created.append(att["id"])

    st.build_index()
    flash(f"{len(created)} file{'s' if len(created) != 1 else ''} attached.", "success")
    return redirect(
        url_for("views.record_detail", org_id=org_id, collection=collection, rec_id=rec_id)
    )


# ---------------------------------------------------------------------------
# revision preview
# ---------------------------------------------------------------------------
def _revision_payload(org_id: str, collection: str, rec_id: str, stamp: str) -> dict:
    """Everything the preview modal needs for one revision."""
    st = store()
    current = st.get_record(org_id, collection, rec_id)
    rev = st.read_revision(org_id, collection, rec_id, stamp)

    # The revision file is the record as it was *before* that edit, plus the
    # document body captured at the same time.
    old = {k: v for k, v in rev.items() if not k.startswith("_")}
    new = {k: v for k, v in current.items() if not k.startswith("_")}

    if collection == "documents":
        old_body = rev.get("_body") or ""
        new_body = st.read_doc_body(org_id, rec_id)
    else:
        old_body = str(old.get("notes") or "")
        new_body = str(new.get("notes") or "")

    changed = []
    ignore = {"updated_at", "updated_by", "revision"}
    for key in sorted(set(old) | set(new)):
        if key in ignore:
            continue
        if old.get(key) != new.get(key):
            changed.append({
                "field": key,
                "old": _display_value(old.get(key)),
                "new": _display_value(new.get(key)),
            })

    body_changed = old_body.strip() != new_body.strip()

    return {
        "stamp": stamp,
        "when": rev.get("updated_at") or "",
        "by": rev.get("updated_by") or "",
        "revision": rev.get("revision"),
        "title": rev.get("name") or rev.get("title") or rec_id,
        "changed": changed,
        "body_changed": body_changed,
        "old_body": old_body,
        "new_body": new_body,
        "old_body_html": render_markdown(old_body),
        "new_body_html": render_markdown(new_body),
        "has_body": bool(old_body or new_body),
        "collection": collection,
        "record_id": rec_id,
        "restorable": collection == "documents",
    }


def _display_value(value) -> str:
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


@bp.get("/o/<org_id>/<collection>/<rec_id>/revision/<stamp>")
def revision_preview(org_id: str, collection: str, rec_id: str, stamp: str):
    """JSON payload for the revision preview modal."""
    if collection not in ORG_COLLECTIONS:
        abort(404)
    get_org_or_404(org_id)
    try:
        payload = _revision_payload(org_id, collection, rec_id, stamp)
    except NotFound:
        return jsonify({"error": "Revision not found"}), 404
    return jsonify(payload)


@bp.get("/o/<org_id>/documents/<doc_id>/revision/<stamp>/view")
def revision_preview_page(org_id: str, doc_id: str, stamp: str):
    """Standalone page for a revision, so the modal has a no-JS fallback."""
    get_org_or_404(org_id)
    rec = get_record_or_404(org_id, "documents", doc_id)
    try:
        payload = _revision_payload(org_id, "documents", doc_id, stamp)
    except NotFound:
        abort(404)
    return render_template("revision_view.html", page="documents", org=None,
                           rec=rec, rev=payload, collection="documents",
                           back_url=url_for("views.record_detail", org_id=org_id,
                                            collection="documents", rec_id=doc_id))
