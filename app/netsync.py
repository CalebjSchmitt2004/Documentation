"""Networks, IPAM subnets and configurations, kept in step.

The vault has two ways to describe a network: a *Network* record (the
documentation view — type, VLAN, gateway, DHCP notes) and an IPAM *subnet*
(the address-plan view — CIDR, host table, scan results). Keeping those two
sets of facts apart was a documentation problem waiting to happen, so this
module makes them the same thing seen from two sides.

The rules
---------
1. **A subnet creates its Network.** ``Ipam.create_subnet`` calls
   :func:`create_network_for_subnet`, which writes a ``networks`` record with
   ``ipam_enabled`` on and ``subnet_id`` pointing back.
2. **A Network can adopt a subnet.** ``ipam_enabled`` on a network record with
   no ``subnet_id`` yet creates the subnet on first save.
3. **Either side can be promoted to IPAM.** ``enable_ipam_for_network`` builds
   the subnet from the network's CIDR, seeding the host table with the gateway
   and any configuration addresses that fall inside it.
4. **Edits flow one way per save.** :func:`push_network_to_subnet` and
   :func:`push_subnet_to_network` copy only the fields both sides understand,
   and only when they actually differ, so saving a form never writes a record
   that is already correct (which would burn a revision).
5. **Configurations join by address.** :func:`sync_config_to_networks` finds
   the network for a configuration's ``primary_ip`` and stamps
   ``network_id``/``network_name``/``subnet_id`` on the configuration and files
   ``configuration_id`` on the IPAM host row. :func:`resync_org` re-runs that
   for the whole organization.

Deliberately **not** done: deleting a network when its subnet goes, or the
reverse. A documented network outlives its address plan; the link is cleared
and the record is kept.
"""

from __future__ import annotations

from typing import Any

from .linking import make_ref
from .utils import iso

#: Fields that mean the same thing on both a network record and an IPAM subnet.
SHARED_FIELDS = ("name", "vlan", "gateway", "description")


class SyncError(ValueError):
    """A synchronisation that cannot be performed as asked."""


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _norm(value: Any) -> str:
    """Normalise for comparison.

    Numbers are the trap here: a VLAN typed into a number field arrives as
    ``77`` from one screen and ``"77"`` from another, and ``77.0`` from a form
    that ran through ``float()``. They are the same VLAN, so the comparison has
    to say so — otherwise every save looks like a change and burns a revision.
    """
    if isinstance(value, bool):
        return "1" if value else ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value if value is not None else "").strip()
    if text.endswith(".0") and text[:-2].isdigit():
        return text[:-2]
    return text


# ---------------------------------------------------------------------------
# finders
# ---------------------------------------------------------------------------
def network_for_subnet(store, org_id: str, subnet_id: str) -> dict | None:
    for net in store.list_records(org_id, "networks"):
        if net.get("subnet_id") == subnet_id:
            return net
    return None


def subnet_for_network(ipam, org_id: str, network: dict) -> dict | None:
    subnet_id = _norm(network.get("subnet_id"))
    if not subnet_id:
        return None
    from .storage import NotFound

    try:
        return ipam.get_subnet(org_id, subnet_id)
    except NotFound:
        return None


def network_for_address(store, org_id: str, address: str) -> dict | None:
    """The most specific network whose CIDR contains ``address``."""
    if not _norm(address):
        return None
    from .ipam import in_network

    best: dict | None = None
    best_prefix = -1
    for net in store.list_records(org_id, "networks"):
        cidr = _norm(net.get("subnet"))
        if not cidr or not in_network(address, cidr):
            continue
        try:
            prefix = int(cidr.split("/")[1])
        except (IndexError, ValueError):
            prefix = 0
        if prefix > best_prefix:
            best, best_prefix = net, prefix
    if best:
        return best
    # No Network record covers it: fall back to an IPAM subnet and report the
    # network that represents it, if one exists.
    from .ipam import Ipam, in_network as _in

    for subnet in Ipam(store).list_subnets(org_id):
        if _in(address, subnet.get("network", "")):
            return network_for_subnet(store, org_id, subnet["id"])
    return None


# ---------------------------------------------------------------------------
# subnet -> network
# ---------------------------------------------------------------------------
def create_network_for_subnet(store, org_id: str, subnet: dict, actor: str = "system") -> dict:
    """Write the Network record that represents ``subnet``.

    If the organization already documents a network with this exact CIDR — the
    common case when someone documented their networks before opening IPAM —
    that record is *adopted* rather than duplicated. Two records for one subnet
    is the single most confusing state this feature could produce.
    """
    existing = network_for_subnet(store, org_id, subnet["id"])
    if existing:
        return existing

    cidr = subnet.get("network", "")
    from .ipam import normalize_network

    try:
        canonical = str(normalize_network(cidr))
    except Exception:
        canonical = _norm(cidr)
    for candidate in store.list_records(org_id, "networks"):
        if _norm(candidate.get("subnet_id")):
            continue                     # already owns a different subnet
        try:
            their_cidr = str(normalize_network(candidate.get("subnet", "")))
        except Exception:
            their_cidr = _norm(candidate.get("subnet"))
        if their_cidr and their_cidr == canonical:
            adopted = store.update_record(
                org_id, "networks", candidate["id"],
                {"ipam_enabled": True, "subnet_id": subnet["id"]}, actor,
            )
            store.log_activity(
                actor, "sync", "networks", candidate["id"], org_id,
                candidate.get("name", ""),
                {"event": "existing network adopted subnet", "subnet_id": subnet["id"]},
            )
            return adopted
    has_vlan = bool(_norm(subnet.get("vlan")))
    payload = {
        "name": subnet.get("name") or cidr,
        "network_type": "VLAN" if has_vlan else "LAN",
        "subnet": cidr,
        "gateway": subnet.get("gateway", ""),
        "vlan_id": _norm(subnet.get("vlan")),
        "dhcp_range": "",
        "description": subnet.get("description", ""),
        "notes": f"Address plan managed in IPAM. Subnet `{cidr}`.",
        "tags": ["ipam"],
        # --- the link ---
        "ipam_enabled": True,
        "subnet_id": subnet["id"],
    }
    record = store.create_record(org_id, "networks", payload, actor)
    store.log_activity(
        actor,
        "sync",
        "networks",
        record["id"],
        org_id,
        payload["name"],
        {"event": "network created from subnet", "subnet_id": subnet["id"]},
    )
    return record


def sync_subnet_name_to_network(store, org_id: str, subnet: dict, actor: str = "system") -> dict | None:
    """After a subnet edit, refresh the network that mirrors it."""
    network = network_for_subnet(store, org_id, subnet["id"])
    if not network:
        return None
    return push_subnet_to_network(store, org_id, subnet, network, actor)


def push_subnet_to_network(store, org_id: str, subnet: dict, network: dict, actor: str = "system") -> dict | None:
    """Copy subnet facts onto its network — only the fields that changed."""
    patch: dict[str, Any] = {"ipam_enabled": True, "subnet_id": subnet["id"]}

    if _norm(subnet.get("network")) and _norm(subnet.get("network")) != _norm(network.get("subnet")):
        patch["subnet"] = subnet["network"]
    for field in ("name", "gateway", "description"):
        new = _norm(subnet.get(field))
        if new and new != _norm(network.get(field)):
            patch[field] = subnet[field]
    vlan = _norm(subnet.get("vlan"))
    if vlan and vlan != _norm(network.get("vlan_id")):
        patch["vlan_id"] = vlan
        if _norm(network.get("network_type")) in ("", "LAN"):
            patch["network_type"] = "VLAN"

    if _unchanged(network, patch):
        return network
    return store.update_record(org_id, "networks", network["id"], patch, actor)


# ---------------------------------------------------------------------------
# network -> subnet
# ---------------------------------------------------------------------------
def push_network_to_subnet(store, org_id: str, network: dict, ipam, actor: str = "system") -> dict | None:
    """Copy network facts onto its subnet. Creates the subnet if it is missing."""
    if not _truthy(network.get("ipam_enabled")):
        return None

    subnet = subnet_for_network(ipam, org_id, network)
    if not subnet:
        return _create_subnet_from_network(store, org_id, network, ipam, actor)

    patch: dict[str, Any] = {}
    for field in SHARED_FIELDS:
        new = _norm(network.get(field))
        candidate = _norm(network.get("vlan_id")) if field == "vlan" else new
        if field == "vlan":
            new = candidate
        if new and new != _norm(subnet.get(field)):
            patch[field] = new

    if not patch:
        return subnet
    updated = ipam.update_subnet(org_id, subnet["id"], patch, actor)
    # The subnet's own name feeds the address table's labels; keep host rows in
    # step when the CIDR itself changed (it cannot, update_subnet has no
    # "network" field, so this is only ever metadata).
    return updated


def _create_subnet_from_network(store, org_id: str, network: dict, ipam, actor: str) -> dict | None:
    """Build an IPAM subnet out of a network record that opted in."""
    from .ipam import SubnetError

    cidr = _norm(network.get("subnet"))
    if not cidr:
        raise SyncError(
            "This network has no Subnet / CIDR, so there is no address plan to create. "
            "Add a CIDR such as 10.0.0.0/24 first."
        )
    try:
        subnet = ipam.create_subnet(
            org_id,
            cidr,
            name=_norm(network.get("name")) or cidr,
            vlan=_norm(network.get("vlan_id")),
            gateway=_norm(network.get("gateway")),
            dns="",
            description=_norm(network.get("description")),
            actor=actor,
        )
    except SubnetError as exc:
        raise SyncError(str(exc)) from exc

    # Stamp the back-reference on the network and seed the host table.
    store.update_record(
        org_id, "networks", network["id"],
        {"subnet_id": subnet["id"], "ipam_enabled": True}, actor,
    )
    seed_subnet_from_configs(store, org_id, subnet, ipam, actor)
    store.log_activity(
        actor, "sync", "networks", network["id"], org_id, network.get("name", ""),
        {"event": "subnet created from network", "subnet_id": subnet["id"]},
    )
    return subnet


def disable_ipam_for_network(store, org_id: str, network: dict, actor: str = "system") -> dict:
    """Switch IPAM off. The subnet is kept; only the link is cleared."""
    patch = {"ipam_enabled": False}
    store.update_record(org_id, "networks", network["id"], patch, actor)
    store.log_activity(
        actor, "sync", "networks", network["id"], org_id, network.get("name", ""),
        {"event": "ipam disabled"},
    )
    return {**network, **patch}


# ---------------------------------------------------------------------------
# seeding
# ---------------------------------------------------------------------------
def seed_subnet_from_configs(store, org_id: str, subnet: dict, ipam, actor: str = "system") -> int:
    """Fill a fresh subnet's host table from the configurations inside it."""
    from .ipam import in_network

    touched = 0
    cidr = subnet.get("network", "")
    for cfg in store.list_records(org_id, "configurations"):
        address = _norm(cfg.get("primary_ip"))
        if not address or not in_network(address, cidr):
            continue
        status = {
            "Server": "device",
            "Firewall": "device",
            "Router": "device",
            "Switch": "device",
            "Access Point": "device",
            "Workstation": "device",
            "Printer": "static",
            "NAS": "static",
            "SAN": "static",
            "VM": "vm",
        }.get(_norm(cfg.get("configuration_type")), "device")
        ipam.update_host(org_id, subnet["id"], address, {
            "status": status,
            "hostname": _norm(cfg.get("hostname")) or _norm(cfg.get("name")),
            "description": _norm(cfg.get("name")),
            "mac": _norm(cfg.get("mac_address")),
            "model": _norm(cfg.get("model")),
            "configuration_id": cfg["id"],
        }, actor)
        touched += 1
    return touched


# ---------------------------------------------------------------------------
# configuration <-> network
# ---------------------------------------------------------------------------
def sync_config_to_networks(store, org_id: str, config: dict, actor: str = "system") -> dict | None:
    """Stamp a configuration with the network its primary IP belongs to.

    Also files the reverse pointer on the IPAM host row, so the address table
    can link straight to the asset.
    """
    address = _norm(config.get("primary_ip"))
    network = network_for_address(store, org_id, address) if address else None

    if not network:
        if config.get("network_id") or config.get("network_name") or config.get("subnet_id"):
            store.update_record(
                org_id, "configurations", config["id"],
                {"network_id": "", "network_name": "", "subnet_id": "", "vlan_id": ""},
                actor,
            )
        return None

    patch: dict[str, Any] = {}
    if _norm(network.get("id")) != _norm(config.get("network_id")):
        patch["network_id"] = network["id"]
        patch["network_name"] = _norm(network.get("name"))
    elif _norm(network.get("name")) != _norm(config.get("network_name")):
        patch["network_name"] = _norm(network.get("name"))
    if _norm(network.get("subnet_id")) != _norm(config.get("subnet_id")):
        patch["subnet_id"] = _norm(network.get("subnet_id"))
    vlan = _norm(network.get("vlan_id"))
    if vlan != _norm(config.get("vlan_id")):
        patch["vlan_id"] = vlan

    if patch:
        config = store.update_record(org_id, "configurations", config["id"], patch, actor)

    # Reverse pointer on the IPAM row: the address table should show the asset
    # that claims this address, and a row that was 'free' is now demonstrably
    # in use, so promote it rather than leaving a contradiction on screen.
    subnet_id = _norm(network.get("subnet_id"))
    if subnet_id and address:
        try:
            ipam_host = _find_ipam_host(store, org_id, subnet_id, address)
        except Exception:
            ipam_host = None
        if ipam_host:
            patch: dict[str, Any] = {}
            if _norm(ipam_host.get("configuration_id")) != config["id"]:
                patch["configuration_id"] = config["id"]
            if _norm(ipam_host.get("status")) in ("", "free"):
                patch["status"] = _status_for_config(config)
            if not _norm(ipam_host.get("hostname")):
                patch["hostname"] = _norm(config.get("hostname")) or _norm(config.get("name"))
            if not _norm(ipam_host.get("mac")):
                patch["mac"] = _norm(config.get("mac_address"))
            if patch:
                from .ipam import Ipam

                Ipam(store).update_host(org_id, subnet_id, address, patch, actor)
    return network


def _status_for_config(config: dict) -> str:
    return {
        "Server": "device", "Workstation": "device", "Firewall": "device",
        "Router": "device", "Switch": "device", "Access Point": "device",
        "Printer": "static", "NAS": "static", "SAN": "static",
        "UPS": "static", "VM": "vm",
    }.get(_norm(config.get("configuration_type")), "device")


def _find_ipam_host(store, org_id: str, subnet_id: str, address: str) -> dict | None:
    from .ipam import Ipam

    return Ipam(store).get_host(org_id, subnet_id, address)


def resync_org(store, org_id: str, actor: str = "system") -> dict:
    """Re-derive every cross-reference in an organization.

    Run after imports, after a bulk edit, and from Settings → Re-sync. Reports
    counts so the flash message can be specific.
    """
    from .ipam import Ipam

    ipam = Ipam(store)
    report = {
        "subnets_created": 0,
        "networks_created": 0,
        "configs_linked": 0,
        "hosts_linked": 0,
    }

    # 1. every subnet gets a network
    for subnet in ipam.list_subnets(org_id):
        before = network_for_subnet(store, org_id, subnet["id"])
        if not before:
            create_network_for_subnet(store, org_id, subnet, actor)
            report["networks_created"] += 1

    # 2. every ipam-enabled network without a subnet gets one (best effort)
    for net in store.list_records(org_id, "networks"):
        if not _truthy(net.get("ipam_enabled")) or _norm(net.get("subnet_id")):
            continue
        if not _norm(net.get("subnet")):
            continue
        try:
            push_network_to_subnet(store, org_id, net, ipam, actor)
            report["subnets_created"] += 1
        except SyncError:
            continue

    # 3. every configuration joins the network its address lives in
    for cfg in store.list_records(org_id, "configurations"):
        if sync_config_to_networks(store, org_id, cfg, actor):
            report["configs_linked"] += 1

    # 4. every network's subnet mirrors it
    for net in store.list_records(org_id, "networks"):
        if not _truthy(net.get("ipam_enabled")):
            continue
        try:
            push_network_to_subnet(store, org_id, net, ipam, actor)
        except SyncError:
            continue

    store.build_index()
    store.log_activity(
        actor, "sync", "organizations", org_id, org_id, "re-synced", report
    )
    return report


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "y"}


def _unchanged(record: dict, patch: dict) -> bool:
    for key, value in patch.items():
        current = record.get(key)
        if isinstance(value, bool) or isinstance(current, bool):
            if _truthy(current) != _truthy(value):
                return False
        elif _norm(current) != _norm(value):
            return False
    return True


# ---------------------------------------------------------------------------
# summaries for templates
# ---------------------------------------------------------------------------
def network_summary(store, org_id: str, network: dict) -> dict:
    """The IPAM strip shown on a network's detail page and table row."""
    from .ipam import Ipam

    out = {
        "ipam_enabled": _truthy(network.get("ipam_enabled")),
        "subnet_id": _norm(network.get("subnet_id")),
        "subnet": None,
        "stats": None,
        "used": 0,
        "total": 0,
        "percent": 0.0,
        "devices": [],
    }
    if not _truthy(network.get("ipam_enabled")):
        return out
    ipam = Ipam(store)
    subnet = subnet_for_network(ipam, org_id, network)
    if not subnet:
        return out
    stats = ipam.subnet_stats(org_id, subnet["id"])
    out["subnet"] = subnet
    out["stats"] = stats
    out["used"] = stats["used"]
    out["total"] = stats["total"]
    out["percent"] = stats["percent"]
    return out


def network_devices(store, org_id: str, network: dict) -> list[dict]:
    """Configurations documented as living on this network."""
    net_id = _norm(network.get("id"))
    out = []
    for cfg in store.list_records(org_id, "configurations"):
        if _norm(cfg.get("network_id")) == net_id:
            out.append(cfg)
    return out


def subnet_network_map(store, org_id: str) -> dict[str, dict]:
    """``subnet_id -> network`` for the whole organization, in one pass.

    :func:`network_for_subnet` walks every network record, which is fine for one
    lookup but quadratic on a dashboard that renders every subnet. This builds
    the index once so callers can annotate a page of rows cheaply.
    """
    out: dict[str, dict] = {}
    for net in store.list_records(org_id, "networks"):
        subnet_id = _norm(net.get("subnet_id"))
        # First writer wins: a legacy vault can have two networks pointing at the
        # same subnet, and showing one of them beats showing a random one.
        if subnet_id and subnet_id not in out:
            out[subnet_id] = net
    return out


def documentation_gaps(store, org_id: str) -> dict:
    """The two ways the network/IPAM story can be left half-told.

    * A subnet with no Network record is address data nobody documented — the
      next person to look at the vault cannot tell what it is for.
    * A network with ``ipam_enabled`` but no subnet is a promise the vault made
      and did not keep: the toggle says IPAM tracks it, but there is no address
      plan to look at (usually because the CIDR was never filled in).

    Both are cheap to compute and both are worth surfacing, which is why the
    dashboard and Settings share this one function rather than each having its
    own idea of what `drift` means.
    """
    from .ipam import Ipam

    linked = subnet_network_map(store, org_id)
    subnets = Ipam(store).list_subnets(org_id)
    orphan_subnets = [s for s in subnets if s["id"] not in linked]

    missing_subnet = [
        net
        for net in store.list_records(org_id, "networks")
        if _truthy(net.get("ipam_enabled"))
        and not _norm(net.get("subnet_id"))
        # A network with no CIDR cannot have a subnet at all, so it is a
        # different (form-level) problem and would otherwise nag forever.
        and _norm(net.get("subnet"))
    ]
    return {
        "subnets_without_network": orphan_subnets,
        "networks_without_subnet": missing_subnet,
        "orphan_count": len(orphan_subnets),
        "missing_count": len(missing_subnet),
        "total": len(orphan_subnets) + len(missing_subnet),
        "subnet_count": len(subnets),
    }


def documentation_gaps_for_orgs(store, orgs: list[dict]) -> dict:
    """Aggregate :func:`documentation_gaps` across organizations.

    Settings needs the counts *and* the offending records (the callout links to
    them), so each gap keeps its ``org_id``/``org_name`` for the template.
    """
    orphans: list[dict] = []
    missing: list[dict] = []
    subnets = 0
    for org in orgs:
        gaps = documentation_gaps(store, org["id"])
        subnets += gaps["subnet_count"]
        for subnet in gaps["subnets_without_network"]:
            orphans.append({**subnet, "org_id": org["id"], "org_name": org.get("name")})
        for net in gaps["networks_without_subnet"]:
            missing.append({**net, "org_id": org["id"], "org_name": org.get("name")})
    return {
        "subnets_without_network": orphans,
        "networks_without_subnet": missing,
        "orphan_count": len(orphans),
        "missing_count": len(missing),
        "total": len(orphans) + len(missing),
        "subnet_count": subnets,
    }
