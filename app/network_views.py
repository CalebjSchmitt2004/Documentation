"""Network ↔ IPAM actions that are not plain subnet lifecycle.

``ipam_views`` owns subnets: create, edit, scan, delete. It should not also own
"turn IPAM on for this *network record*", because that is a network-side verb —
it starts from a documented network and asks IPAM to catch up, not the other way
round. Keeping the two directions in separate modules means each file's docstring
can state one rule.

Every route here is a POST, flashes a specific sentence on success, and turns
:class:`~app.netsync.SyncError` / :class:`~app.ipam.SubnetError` into an error
flash. A sync that cannot be performed is a message to read, never a 500 — the
records on disk are still perfectly valid.
"""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, g, redirect, url_for

from .ipam import Ipam, SubnetError
from .netsync import (SyncError, create_network_for_subnet, disable_ipam_for_network,
                      network_for_subnet, push_network_to_subnet, push_subnet_to_network,
                      subnet_for_network)
from .storage import NotFound
from .utils import coerce_bool

bp = Blueprint("netops", __name__)


def store():
    return current_app.extensions["store"]


def actor() -> str:
    return getattr(g, "username", "system")


def _org_or_404(org_id: str) -> dict:
    try:
        return store().get_org(org_id)
    except NotFound:
        abort(404)


def _network_or_404(org_id: str, net_id: str) -> dict:
    try:
        return store().get_record(org_id, "networks", net_id)
    except NotFound:
        abort(404)


def _subnet_or_404(org_id: str, subnet_id: str) -> dict:
    try:
        return Ipam(store()).get_subnet(org_id, subnet_id)
    except NotFound:
        abort(404)


def _back(org_id: str, net_id: str):
    """Return to the network's detail page, which is where the buttons live."""
    return redirect(
        url_for("views.record_detail", org_id=org_id, collection="networks", rec_id=net_id)
    )


# ---------------------------------------------------------------------------
# enable / disable
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/networks/<net_id>/ipam/enable")
def network_ipam_enable(org_id: str, net_id: str):
    """Switch IPAM on and build the subnet, in that order.

    ``push_network_to_subnet`` reads ``ipam_enabled`` off the record it is given,
    so the flag has to be on before the push or it returns ``None`` and nothing
    happens. The flag is written first for exactly that reason.
    """
    _org_or_404(org_id)
    network = _network_or_404(org_id, net_id)
    st = store()

    if not str(network.get("subnet") or "").strip():
        flash(
            "Add a Subnet / CIDR to this network first — IPAM has nothing to "
            "build an address plan from.",
            "error",
        )
        return _back(org_id, net_id)

    updated = st.update_record(org_id, "networks", net_id, {"ipam_enabled": True}, actor())
    try:
        subnet = push_network_to_subnet(st, org_id, updated, Ipam(st), actor())
    except SyncError as exc:
        # Leave the flag on: the user asked for IPAM, and the detail page will
        # now explain what is still missing instead of silently reverting.
        flash(f"IPAM is on, but the subnet could not be created: {exc}", "error")
        return _back(org_id, net_id)
    except SubnetError as exc:
        flash(f"IPAM is on, but the subnet could not be created: {exc}", "error")
        return _back(org_id, net_id)

    st.build_index()
    if subnet:
        flash(
            f"IPAM turned on. Subnet {subnet.get('network', '')} now holds "
            f"{subnet.get('usable_hosts', 0)} addresses.",
            "success",
        )
    else:
        flash("IPAM turned on. The subnet will be created on the next save.", "success")
    return _back(org_id, net_id)


@bp.post("/o/<org_id>/networks/<net_id>/ipam/disable")
def network_ipam_disable(org_id: str, net_id: str):
    """Switch IPAM off. Deliberately keeps the subnet — see netsync's docstring."""
    _org_or_404(org_id)
    network = _network_or_404(org_id, net_id)
    st = store()
    subnet = subnet_for_network(Ipam(st), org_id, network)
    disable_ipam_for_network(st, org_id, network, actor())
    st.build_index()

    if subnet:
        flash(
            f"IPAM turned off. The subnet {subnet.get('network', '')} is kept, so "
            "nothing is lost — switch it back on to relink.",
            "success",
        )
    else:
        flash("IPAM turned off.", "success")
    return _back(org_id, net_id)


# ---------------------------------------------------------------------------
# force a sync both ways
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/networks/<net_id>/ipam/sync")
def network_ipam_sync(org_id: str, net_id: str):
    """Push the network onto its subnet, then pull the subnet back.

    Both directions in one button because that is how you recover from a hand
    edit on either side: whichever copy is stale gets corrected by the other,
    and the fields they share end up identical either way.
    """
    _org_or_404(org_id)
    network = _network_or_404(org_id, net_id)
    st = store()
    ip = Ipam(st)

    if not coerce_bool(network.get("ipam_enabled")):
        flash("IPAM is off for this network. Turn it on to sync an address plan.", "error")
        return _back(org_id, net_id)

    try:
        subnet = push_network_to_subnet(st, org_id, network, ip, actor())
        if subnet:
            # Re-read the network: the push may have created the subnet and
            # stamped subnet_id on the record we are holding a stale copy of.
            fresh = _network_or_404(org_id, net_id)
            network = push_subnet_to_network(st, org_id, subnet, fresh, actor()) or fresh
    except SyncError as exc:
        flash(str(exc), "error")
        return _back(org_id, net_id)
    except SubnetError as exc:
        flash(str(exc), "error")
        return _back(org_id, net_id)

    st.build_index()
    if subnet:
        flash(
            f"Network and subnet {subnet.get('network', '')} re-synced in both "
            "directions.",
            "success",
        )
    else:
        flash("Nothing to sync: this network has no subnet yet.", "error")
    return _back(org_id, net_id)


# ---------------------------------------------------------------------------
# subnet side: create / repair the network record
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/ipam/<subnet_id>/network")
def subnet_create_network(org_id: str, subnet_id: str):
    """Give a legacy subnet the Network record it should always have had.

    ``create_network_for_subnet`` now *adopts* an existing network with the same
    CIDR rather than writing a duplicate, so the flash has to say which of the
    two happened — "created" when there was no link before the call, "linked"
    when there was already a network for this CIDR.
    """
    _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    st = store()
    adopted = network_for_subnet(st, org_id, subnet_id) is not None
    try:
        network = create_network_for_subnet(st, org_id, subnet, actor())
    except SubnetError as exc:
        flash(f"The network record could not be created: {exc}", "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))
    except SyncError as exc:
        flash(f"The network record could not be created: {exc}", "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))

    st.build_index()
    name = network.get("name") or network.get("subnet") or network["id"]
    if adopted:
        flash(f"This subnet is documented as “{name}”.", "success")
    else:
        flash(f"Network record “{name}” created for {subnet.get('network')}.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))


# ---------------------------------------------------------------------------
# subnet side: push / pull
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/ipam/<subnet_id>/network/push")
def subnet_push_to_network(org_id: str, subnet_id: str):
    """Copy subnet facts onto its network record."""
    _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    st = store()
    network = network_for_subnet(st, org_id, subnet_id)
    if not network:
        flash("This subnet has no network record yet. Create one first.", "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))
    try:
        push_subnet_to_network(st, org_id, subnet, network, actor())
    except SyncError as exc:
        flash(str(exc), "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))
    st.build_index()
    flash(f"Pushed subnet details to “{network.get('name') or network['id']}”.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))


@bp.post("/o/<org_id>/ipam/<subnet_id>/network/pull")
def subnet_pull_from_network(org_id: str, subnet_id: str):
    """Copy network facts onto this subnet."""
    _org_or_404(org_id)
    subnet = _subnet_or_404(org_id, subnet_id)
    st = store()
    network = network_for_subnet(st, org_id, subnet_id)
    if not network:
        flash("This subnet has no network record yet. Create one first.", "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))
    try:
        push_network_to_subnet(st, org_id, network, Ipam(st), actor())
    except (SyncError, SubnetError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))
    st.build_index()
    flash(f"Pulled details from “{network.get('name') or network['id']}”.", "success")
    return redirect(url_for("ipam.subnet_detail", org_id=org_id, subnet_id=subnet_id))


# ---------------------------------------------------------------------------
# settings: re-sync every organization
# ---------------------------------------------------------------------------
@bp.post("/settings/networks/resync")
def settings_networks_resync():
    """Re-derive every network ↔ subnet ↔ configuration link, vault-wide.

    Runs :func:`~app.netsync.resync_org` per organization and reports the summed
    counts, because "Re-sync" with no numbers is a button nobody can trust.
    """
    from .netsync import resync_org
    from .rack_links import resync_org_racks

    st = store()
    orgs = st.list_orgs()
    totals = {"networks_created": 0, "subnets_created": 0, "configs_linked": 0, "hosts_linked": 0}
    rack_totals = {"configurations_updated": 0, "stamps_cleared": 0}
    failed: list[str] = []
    for org in orgs:
        try:
            report = resync_org(st, org["id"], actor())
        except Exception as exc:            # one broken org must not stop the rest
            failed.append(f"{org.get('name') or org['id']} ({exc})")
            continue
        for key in totals:
            totals[key] += int(report.get(key, 0) or 0)

        # Rack stamps are derived the same way, so one button repairs the whole
        # chain: network -> subnet -> configuration -> rack -> cables -> guests.
        try:
            rack_report = resync_org_racks(st, org["id"], actor())
        except Exception as exc:
            failed.append(f"{org.get('name') or org['id']} racks ({exc})")
            continue
        for key in rack_totals:
            rack_totals[key] += int(rack_report.get(key, 0) or 0)

    st.build_index()
    def _count(n: int, noun: str) -> str:
        return f"{n} {noun}{'' if n == 1 else 's'}"

    parts = [
        _count(totals["networks_created"], "network") + " created",
        _count(totals["subnets_created"], "subnet") + " created",
        _count(totals["configs_linked"], "configuration") + " linked",
        _count(rack_totals["configurations_updated"], "rack stamp") + " refreshed",
    ]
    if rack_totals["stamps_cleared"]:
        parts.append(_count(rack_totals["stamps_cleared"], "stale stamp") + " cleared")
    flash(f"Re-sync complete across {len(orgs) - len(failed)} organization"
          f"{'' if len(orgs) - len(failed) == 1 else 's'}: " + ", ".join(parts) + ".", "success")
    if failed:
        flash("Could not re-sync: " + "; ".join(failed), "error")
    return redirect(url_for("views.settings") + "#panel-networks")
