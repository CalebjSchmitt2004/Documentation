"""IPAM routes: dashboard, subnet detail, scanning, device promotion."""
from __future__ import annotations

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect,
                   render_template, request, url_for)

from .ipam import (IP_STATUSES, MAX_HOSTS, Ipam, SubnetError, normalize_network,
                   usable_hosts)
from .utils import iso

bp = Blueprint("ipam", __name__)


def store():
    return current_app.extensions["store"]


def ipam() -> Ipam:
    return Ipam(store())


def actor() -> str:
    return getattr(g, "username", "system")


def _org_or_404(org_id: str) -> dict:
    from .storage import NotFound

    try:
        return store().get_org(org_id)
    except NotFound:
        abort(404)


def _subnet_or_404(org_id: str, subnet_id: str) -> dict:
    from .storage import NotFound

    try:
        return ipam().get_subnet(org_id, subnet_id)
    except NotFound:
        abort(404)


# ---------------------------------------------------------------------------
# global IPAM dashboard
# ---------------------------------------------------------------------------
@bp.get("/ipam")
def dashboard():
    st = store()
    ip = ipam()
    orgs = st.list_orgs()

    # multi-org: aggregate everything; single-org: just the primary org
    settings = current_app.extensions["settings"]
    from .views import resolve_primary_org

    if settings.is_single_org():
        primary = resolve_primary_org(orgs, settings)
        orgs = [primary] if primary else []

    per_org = []
    totals = {"subnets": 0, "addresses": 0, "used": 0, "free": 0,
              "devices": 0, "offline": 0}
    for org in orgs:
        summary = ip.overview(org["id"])
        for key in ("subnets", "addresses", "used", "free", "devices"):
            totals[key] += summary["totals"][key]
        for entry in summary["subnets"]:
            totals["offline"] += entry["stats"]["counts"].get("offline", 0)
        per_org.append({"org": org, "summary": summary})

    totals["percent"] = (
        round(totals["used"] / totals["addresses"] * 100, 1)
        if totals["addresses"] else 0.0
    )

    # recently scanned / most utilised first
    flat = []
    for entry in per_org:
        for subnet in entry["summary"]["subnets"]:
            flat.append({**subnet, "org_name": entry["org"].get("name"),
                         "org_id": entry["org"]["id"]})
    flat.sort(key=lambda s: (s.get("last_scan_at") or ""), reverse=True)

    # Which subnet belongs to a documented network, and which are documentation
    # gaps. Built per organization in one pass each rather than a scan per row.
    from .netsync import documentation_gaps, subnet_network_map

    linked: dict[str, dict] = {}
    gap_rows: list[dict] = []
    missing: list[dict] = []
    for org in orgs:
        org_links = subnet_network_map(st, org["id"])
        for subnet_id, net in org_links.items():
            linked[subnet_id] = {**net, "org_id": org["id"]}
        org_gaps = documentation_gaps(st, org["id"])
        gap_rows.extend({**s, "org_id": org["id"], "org_name": org.get("name")}
                        for s in org_gaps["subnets_without_network"])
        missing.extend({**n, "org_id": org["id"], "org_name": org.get("name")}
                       for n in org_gaps["networks_without_subnet"])
    gaps = {
        "subnets_without_network": gap_rows,
        "networks_without_subnet": missing,
        "orphan_count": len(gap_rows),
        "missing_count": len(missing),
        "total": len(gap_rows) + len(missing),
    }

    return render_template(
        "ipam_dashboard.html", page="ipam",
        per_org=per_org, totals=totals, subnets=flat,
        orgs=orgs, statuses=IP_STATUSES, max_hosts=MAX_HOSTS,
        linked=linked, gaps=gaps,
    )


# ---------------------------------------------------------------------------
# create a subnet (from the dashboard or the org Networks tab)
# ---------------------------------------------------------------------------
@bp.route("/o/<org_id>/ipam/new", methods=["GET", "POST"])
def subnet_new(org_id: str):
    org = _org_or_404(org_id)
    if request.method == "POST":
        try:
            # The checkbox is opt-*out* ("don't create a network record"), so an
            # absent field means link: a form that has never heard of the option
            # must keep the documented default behaviour.
            link = request.form.get("link_network", "1") != "0"
            subnet = ipam().create_subnet(
                org_id,
                request.form.get("network", ""),
                name=request.form.get("name", ""),
                vlan=request.form.get("vlan", ""),
                gateway=request.form.get("gateway", ""),
                dns=request.form.get("dns", ""),
                description=request.form.get("description", ""),
                actor=actor(),
                link_network=link,
            )
        except SubnetError as exc:
            flash(str(exc), "error")
            return render_template("ipam_subnet_form.html", page="ipam",
                                   org=org, values=request.form,
                                   statuses=IP_STATUSES), 400
        store().build_index()
        if link:
            flash(f"Subnet {subnet['network']} added with "
                  f"{subnet['usable_hosts']} addresses, and a Network record was "
                  "created to document it.", "success")
        else:
            flash(f"Subnet {subnet['network']} added with "
                  f"{subnet['usable_hosts']} addresses. No Network record was "
                  "created.", "success")
        if request.form.get("scan_now") == "1":
            # Run the scan here rather than redirecting: /scan is POST-only, so
            # a redirect would be a GET and return 405 (the subnet was still
            # created, which made the failure look like a phantom error).
            _scan_now(org_id, subnet)
        return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                                subnet_id=subnet["id"]))
    return render_template("ipam_subnet_form.html", page="ipam", org=org,
                           values={}, statuses=IP_STATUSES)


@bp.get("/o/<org_id>/ipam/<subnet_id>")
def subnet_detail(org_id: str, subnet_id: str):
    org = _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    ip = ipam()
    hosts = ip.list_hosts(org_id, subnet_id)
    stats = ip.subnet_stats(org_id, subnet_id)

    show = request.args.get("show", "all")
    if show in ("used", "free"):
        want_free = show == "free"
        hosts = [h for h in hosts if (h.get("status", "free") == "free") == want_free]
    q = (request.args.get("q") or "").strip().lower()
    if q:
        hosts = [h for h in hosts
                 if q in str(h.get("hostname", "")).lower()
                 or q in str(h.get("address", "")).lower()
                 or q in str(h.get("description", "")).lower()]

    from .netsync import subnet_network_map

    from .racks import vlan_colour

    network_links = subnet_network_map(store(), org_id)
    network = network_links.get(subnet_id)
    return render_template(
        "ipam_subnet.html", page="ipam", org=org, subnet=subnet,
        hosts=hosts, stats=stats, statuses=IP_STATUSES, show=show, q=q,
        network=network,
        # Same palette as the rack cables: a VLAN is one colour everywhere.
        network_vlan_colour=vlan_colour(
            (network or {}).get("vlan_id") or subnet.get("vlan"),
            (network or {}).get("name") or subnet.get("name", ""),
        ),
    )


@bp.post("/o/<org_id>/ipam/<subnet_id>/edit")
def subnet_edit(org_id: str, subnet_id: str):
    _org_or_404(org_id)
    _subnet_or_404(org_id, subnet_id)
    ipam().update_subnet(org_id, subnet_id, {
        "name": request.form.get("name", ""),
        "vlan": request.form.get("vlan", ""),
        "gateway": request.form.get("gateway", ""),
        "dns": request.form.get("dns", ""),
        "description": request.form.get("description", ""),
    }, actor())
    # ``update_subnet`` mirrors the shared fields onto the network record as a
    # side effect, so the flash has to say so — a save that silently edits a
    # second record elsewhere is exactly the surprise this feature exists to
    # avoid. Name both sides when there is a network, one when there is not.
    from .netsync import network_for_subnet

    network = network_for_subnet(store(), org_id, subnet_id)
    if network:
        flash(
            f"Subnet updated, and “{network.get('name') or network['id']}” was "
            "updated to match.",
            "success",
        )
    else:
        flash("Subnet updated.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                            subnet_id=subnet_id))


@bp.post("/o/<org_id>/ipam/<subnet_id>/delete")
def subnet_delete(org_id: str, subnet_id: str):
    _org_or_404(org_id)
    ipam().delete_subnet(org_id, subnet_id, actor())
    flash("Subnet deleted.", "success")
    return redirect(url_for("ipam.dashboard"))


# ---------------------------------------------------------------------------
# scanning
# ---------------------------------------------------------------------------
def _scan_now(org_id: str, subnet: dict) -> dict:
    """Run a scan and fold the result in. Shared by the form and the button."""
    from .ipam import scan_network

    results = scan_network(subnet["network"])
    summary = ipam().apply_scan(org_id, subnet["id"], results, actor())
    store().build_index()
    flash(f"Scan complete: {summary['found']} of {summary['total']} addresses "
          f"responded.", "success")
    return summary


@bp.post("/o/<org_id>/ipam/<subnet_id>/scan")
def subnet_scan(org_id: str, subnet_id: str):
    _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    _scan_now(org_id, subnet)
    return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                            subnet_id=subnet_id))


# ---------------------------------------------------------------------------
# individual addresses
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/ipam/<subnet_id>/host/<address>/edit")
def host_edit(org_id: str, subnet_id: str, address: str):
    _org_or_404(org_id)
    _subnet_or_404(org_id, subnet_id)
    try:
        updated = ipam().update_host(org_id, subnet_id, address, {
            "status": request.form.get("status", "free"),
            "hostname": request.form.get("hostname", ""),
            "mac": request.form.get("mac", ""),
            "vendor": request.form.get("vendor", ""),
            "model": request.form.get("model", ""),
            "owner": request.form.get("owner", ""),
            "description": request.form.get("description", ""),
        }, actor())
    except SubnetError as exc:
        flash(str(exc), "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                                subnet_id=subnet_id))
    if updated is None:
        flash(f"Address {address} not found in this subnet.", "error")
    else:
        flash(f"{address} updated.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                            subnet_id=subnet_id))


@bp.post("/o/<org_id>/ipam/<subnet_id>/host/<address>/release")
def host_release(org_id: str, subnet_id: str, address: str):
    _org_or_404(org_id)
    _subnet_or_404(org_id, subnet_id)
    ipam().release_host(org_id, subnet_id, address, actor())
    flash(f"{address} released.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                            subnet_id=subnet_id))


# ---------------------------------------------------------------------------
# promote an IPAM address into a Configuration record
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/ipam/<subnet_id>/host/<address>/promote")
def host_promote(org_id: str, subnet_id: str, address: str):
    """Create a configuration from an IPAM address and link the two.

    The address keeps its IPAM row but gains ``configuration_id``; the new
    configuration gains a ``related_ids`` entry pointing back, so the asset
    appears in Configurations for that organization.
    """
    org = _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    ip = ipam()
    host = ip.get_host(org_id, subnet_id, address)
    if host is None:
        flash(f"Address {address} not in this subnet.", "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id,
                                subnet_id=subnet_id))

    # already promoted? go to the existing configuration instead of duplicating
    if host.get("configuration_id"):
        flash("That address is already linked to a configuration.", "info")
        return redirect(url_for("views.record_detail", org_id=org_id,
                                collection="configurations",
                                rec_id=host["configuration_id"]))

    config_type = request.form.get("configuration_type") or _guess_type(host, subnet)
    name = (request.form.get("name") or host.get("hostname")
            or f"{subnet.get('name') or subnet['network']} {address}")

    record = store().create_record(org_id, "configurations", {
        "name": name,
        "configuration_type": config_type,
        "status": "Active",
        "primary_ip": address,
        "mac_address": host.get("mac", ""),
        "hostname": host.get("hostname", ""),
        "model": host.get("model", ""),
        "notes": _promotion_notes(host, subnet),
        "tags": ["ipam"],
        "related_ids": [f"subnets:{subnet_id}"],
    }, actor())

    ip.update_host(org_id, subnet_id, address, {
        "status": host.get("status") if host.get("status") != "free" else "device",
        "configuration_id": record["id"],
    }, actor())
    store().build_index()
    flash(f"Configuration “{name}” created from {address}.", "success")
    return redirect(url_for("views.record_detail", org_id=org_id,
                            collection="configurations", rec_id=record["id"]))


def _guess_type(host: dict, subnet: dict) -> str:
    """Infer a Configuration Type from the ports an address answered on."""
    ports = set(host.get("ports") or [])
    hostname = str(host.get("hostname", "")).lower()
    if 3389 in ports or 445 in ports or 139 in ports:
        return "Workstation"
    if 22 in ports and 80 not in ports and 443 not in ports:
        return "Server"
    if 80 in ports or 443 in ports or 8080 in ports or 8443 in ports:
        return "Server"
    if "fw" in hostname or "firewall" in hostname:
        return "Firewall"
    if "sw" in hostname or "switch" in hostname:
        return "Switch"
    if "ap" in hostname:
        return "Access Point"
    if "prn" in hostname or "print" in hostname:
        return "Printer"
    return "Other"


def _promotion_notes(host: dict, subnet: dict) -> str:
    lines = [
        f"Promoted from IPAM on {iso()[:10]}.",
        "",
        f"- Subnet: `{subnet.get('network')}`"
        + (f" ({subnet.get('vlan')})" if subnet.get("vlan") else ""),
        f"- Address: `{host.get('address')}`",
    ]
    if host.get("responded_to"):
        lines.append(f"- Responded to: {', '.join(host['responded_to'])}")
    if host.get("mac"):
        lines.append(f"- MAC: `{host['mac']}`")
    if host.get("last_seen"):
        lines.append(f"- Last seen: {host['last_seen']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# JSON API for agents
# ---------------------------------------------------------------------------
@bp.get("/api/v1/ipam")
def api_overview():
    ip = ipam()
    out = []
    for org in store().list_orgs():
        summary = ip.overview(org["id"])
        out.append({
            "organization_id": org["id"],
            "organization": org.get("name"),
            "totals": summary["totals"],
            "subnets": [
                {
                    "id": s["id"], "network": s["network"], "name": s.get("name"),
                    "vlan": s.get("vlan"), "gateway": s.get("gateway"),
                    "last_scan_at": s.get("last_scan_at"),
                    "stats": s["stats"],
                }
                for s in summary["subnets"]
            ],
        })
    return jsonify({"data": out})


@bp.get("/api/v1/ipam/<org_id>/<subnet_id>")
def api_subnet(org_id: str, subnet_id: str):
    ip = ipam()
    try:
        subnet = ip.get_subnet(org_id, subnet_id)
    except Exception:
        return jsonify({"errors": [{"status": "404", "detail": "subnet not found"}]}), 404
    hosts = ip.list_hosts(org_id, subnet_id)
    return jsonify({
        "data": {
            "subnet": subnet,
            "stats": ip.subnet_stats(org_id, subnet_id),
            "hosts": hosts,
        }
    })


@bp.post("/o/<org_id>/ipam/quick")
def subnet_quick(org_id: str):
    """One-field subnet creation used by the dashboard form.

    ``org_id`` used to be missing from the signature, so Flask passed it and this
    raised ``TypeError``: the Quick add form on /ipam was a guaranteed 500.
    """
    org = _org_or_404(org_id)
    try:
        subnet = ipam().create_subnet(org_id, request.form.get("network", ""),
                                      name=request.form.get("name", ""),
                                      actor=actor())
    except SubnetError as exc:
        flash(str(exc), "error")
        return redirect(url_for("ipam.dashboard"))
    store().build_index()
    flash(f"Subnet {subnet['network']} added.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org["id"],
                            subnet_id=subnet["id"]))
