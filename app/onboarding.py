"""First-run experience: a friendly onboarding page when the vault is empty."""

from __future__ import annotations

from flask import Blueprint, current_app, g, redirect, render_template, request, url_for

from .utils import iso

bp = Blueprint("onboarding", __name__)

SAMPLE_TYPES = [
    (
        "Certificate of Insurance",
        "shield",
        [
            ("Carrier", "text", True),
            ("Policy Number", "text", True),
            ("Coverage", "select", False),
            ("Expires", "date", True),
        ],
    ),
    (
        "Backup Job",
        "clock",
        [
            ("Target", "text", True),
            ("Schedule", "text", True),
            ("Retention", "text", False),
            ("Last Result", "select", False),
        ],
    ),
    (
        "Software Licence",
        "key",
        [
            ("Vendor", "text", True),
            ("Seats", "number", True),
            ("Licence Key", "text", False),
            ("Renews", "date", True),
        ],
    ),
]


@bp.get("/welcome")
def welcome():
    st = current_app.extensions["store"]
    if st.list_orgs():
        return redirect(url_for("views.dashboard"))
    return render_template(
        "welcome.html", page="welcome", sample_types=[t[0] for t in SAMPLE_TYPES]
    )


@bp.post("/welcome/sample-types")
def create_sample_types():
    """Create the three starter flexible asset types (idempotent)."""
    from .schemas import FIELD_CATALOGUE  # noqa: F401
    from .utils import slugify

    st = current_app.extensions["store"]
    existing = {t["name"] for t in st.list_fatypes()}
    created = 0
    for name, icon, fields in SAMPLE_TYPES:
        if name in existing:
            continue
        st.save_fatype(
            {
                "id": slugify(name),
                "name": name,
                "icon": icon,
                "description": "Starter type created from the welcome guide.",
                "fields": [
                    {
                        "name": slugify(label, f"f{i}").replace("-", "_"),
                        "label": label,
                        "kind": kind,
                        "in_table": in_table,
                        "width": "full" if kind in ("textarea", "markdown") else "half",
                        "options": [],
                    }
                    for i, (label, kind, in_table) in enumerate(fields)
                ],
                "created_at": iso(),
            }
        )
        created += 1
    st.build_index()
    if created:
        from flask import flash

        flash(
            f"Created {created} starter flexible asset type{'s' if created != 1 else ''}.",
            "success",
        )
    return redirect(url_for("views.dashboard"))


@bp.post("/welcome/organization")
def create_first_org():
    from flask import flash

    st = current_app.extensions["store"]
    name = (request.form.get("name") or "").strip()
    if not name:
        flash("Give the organization a name first.", "error")
        return redirect(url_for("onboarding.welcome"))
    org_id = st.unique_org_id(name)
    now = iso()
    st.save_org(
        {
            "id": org_id,
            "name": name,
            "description": request.form.get("description", ""),
            "city": request.form.get("city", ""),
            "country": request.form.get("country", ""),
            "tags": [],
            "created_at": now,
            "updated_at": now,
            "created_by": getattr(g, "username", "admin"),
            "updated_by": getattr(g, "username", "admin"),
        }
    )
    st.log_activity(
        getattr(g, "username", "admin"), "create", "organizations", org_id, org_id, name
    )
    st.build_index()
    flash(f"Welcome! “{name}” is ready.", "success")
    return redirect(url_for("views.org_detail", org_id=org_id))
