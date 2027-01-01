"""Cross-record stamps for racks, cables and the configurations they touch.

Why this module exists
----------------------
A rack layout is the physical truth: who is in which U, what is plugged into
what. A configuration is the asset record. They describe the same hardware, so a
reader of either should see the other without going looking.

The direction of the copy matters. **The rack is authoritative**; a
configuration only carries a *derived* copy of a few facts a page needs to render
without walking every rack in the organization — which rack it lives in, how many
cables land on it, which VLANs those cables carry, which guests run on it.

Every write goes through :func:`resync_config`, so a caller never has to know
which fields to set. `app/racks.py` calls it after any edit that could change the
answer, and Settings has a whole-vault repair for imported or hand-edited data.

Failure policy
--------------
Stamps are a cache. A stale stamp is a much smaller problem than an edit that
refused to save because a cache refresh raised, so every caller swallows
exceptions. The truth can always be re-derived from the rack files.
"""

from __future__ import annotations

from typing import Any

from .storage import NotFound

#: Fields on a configuration that this module owns. Nothing else writes them.
STAMP_FIELDS = (
    "rack_id",
    "rack_unit",
    "rack_face",
    "rack_height",
    "rack_label",
    "rack_host_device",
    "rack_host_label",
    "rack_cables",
    "vlan_ids",
)


def _blank(value: Any) -> bool:
    return value is None or value == ""


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


# ---------------------------------------------------------------------------
# reading the rack side
# ---------------------------------------------------------------------------
def _rack_index(store, org_id: str) -> list[dict]:
    """Every rack in the org, with its devices and links already loaded.

    Loading once and indexing beats asking ``Racks`` per configuration: a page or
    a re-sync touches every linked asset, and re-reading the same two JSON files
    per record is the one thing that would make this slow.
    """
    from .racks import Racks

    api = Racks(store)
    out = []
    for rack in store.list_records(org_id, "racks"):
        try:
            devices = api.list_devices(org_id, rack["id"])
            links = api.list_links(org_id, rack["id"])
        except (NotFound, OSError, ValueError):
            continue
        out.append({"rack": rack, "devices": devices, "links": links, "api": api})
    return out


def _facts_for(index: list[dict], config_id: str) -> dict:
    """What the racks say about one configuration."""
    facts: dict[str, Any] = {
        "rack": None,
        "device": None,
        "cables": [],
        "guests": [],
        "host": None,
    }
    if not config_id:
        return facts

    for entry in index:
        rack, devices, links = entry["rack"], entry["devices"], entry["links"]
        by_id = {d["id"]: d for d in devices}

        # the device this configuration *is*
        device = next(
            (d for d in devices if _norm(d.get("configuration_id")) == config_id), None
        )
        if device:
            facts["rack"] = rack
            facts["device"] = device
            facts["cables"] = [
                link
                for link in links
                if device["id"] in (link.get("from_device"), link.get("to_device"))
            ]

        # devices this configuration runs *on* (it is a VM/container documented
        # as its own asset, sitting inside a host)
        for host_device in devices:
            for child in host_device.get("children") or []:
                if _norm(child.get("configuration_id")) != config_id:
                    continue
                facts["host"] = {"rack": rack, "device": host_device, "child": child}
                if facts["rack"] is None:
                    facts["rack"] = rack

        # guests running on the device this configuration is
        if device:
            facts["guests"] = [
                child
                for child in device.get("children") or []
                if _norm(child.get("configuration_id"))
            ]

        if facts["device"] is not None:
            break

    return facts


# ---------------------------------------------------------------------------
# the one write path
# ---------------------------------------------------------------------------
def resync_config(store, org_id: str, config_id: Any) -> dict | None:
    """Recompute and write a configuration's rack stamps.

    Returns the patch that was applied (or ``None`` when there was nothing to do
    and nothing to change). Only writes when a value actually differs, so a
    no-op rack edit does not burn a revision on every configuration.
    """
    config_id = _norm(config_id)
    if not config_id:
        return None

    try:
        config = store.get_record(org_id, "configurations", config_id)
    except NotFound:
        return None

    facts = _facts_for(_rack_index(store, org_id), config_id)
    patch = _patch_for(facts)

    current = {key: config.get(key) for key in STAMP_FIELDS}
    if _unchanged(current, patch):
        return None

    store.update_record(org_id, "configurations", config_id, patch, "system")
    return patch


def _patch_for(facts: dict) -> dict:
    """Turn rack facts into the flat fields a configuration stores."""
    rack = facts.get("rack")
    device = facts.get("device")
    cables = facts.get("cables") or []
    guests = facts.get("guests") or []
    host = facts.get("host")

    patch: dict[str, Any] = dict.fromkeys(STAMP_FIELDS, "")

    if rack and device:
        patch["rack_id"] = rack["id"]
        patch["rack_unit"] = device.get("unit", "")
        patch["rack_face"] = device.get("face", "Front")
        patch["rack_height"] = device.get("height", 1)
        patch["rack_label"] = device.get("label", "")
    elif rack and host:
        # the configuration is a guest: it has no U of its own, but the page
        # should still be able to say "runs on HOST in RACK".
        patch["rack_id"] = rack["id"]

    if host:
        patch["rack_host_device"] = host["device"].get("id", "")
        patch["rack_host_label"] = host["device"].get("label", "")

    patch["rack_cables"] = len(cables)

    # distinct VLANs across this device's cables, in a stable numeric order so
    # the stored value does not churn between saves
    vlans = sorted(
        {_norm(link.get("vlan_id")) for link in cables if _norm(link.get("vlan_id"))},
        key=lambda v: (not v.isdigit(), int(v) if v.isdigit() else 0, v),
    )
    patch["vlan_ids"] = vlans
    return patch


def _unchanged(current: dict, patch: dict) -> bool:
    for key, new in patch.items():
        old = current.get(key)
        if isinstance(new, list) or isinstance(old, list):
            if [_norm(v) for v in (old or [])] != [_norm(v) for v in (new or [])]:
                return False
        elif _norm(old) != _norm(new):
            return False
    return True


def clear_config(store, org_id: str, config_id: Any) -> None:
    """Drop every rack stamp — used when a configuration leaves a rack."""
    config_id = _norm(config_id)
    if not config_id:
        return
    try:
        store.update_record(
            org_id, "configurations", config_id,
            dict.fromkeys(STAMP_FIELDS, ""), "system",
        )
    except NotFound:
        return


# ---------------------------------------------------------------------------
# whole-vault repair
# ---------------------------------------------------------------------------
def resync_org_racks(store, org_id: str, actor: str = "system") -> dict:
    """Re-derive every stamp in an organization.

    Run after an import, after hand-editing rack files on disk, and from the
    Settings re-sync button. Reports counts so the flash message can be specific.
    """
    index = _rack_index(store, org_id)
    touched: set[str] = set()
    for entry in index:
        for device in entry["devices"]:
            config_id = _norm(device.get("configuration_id"))
            if config_id:
                touched.add(config_id)
            for child in device.get("children") or []:
                child_config = _norm(child.get("configuration_id"))
                if child_config:
                    touched.add(child_config)

    applied = 0
    cleared = 0
    for config_id in sorted(touched):
        patch = resync_config(store, org_id, config_id)
        if patch:
            applied += 1

    # a configuration that was in a rack and no longer is keeps stale stamps
    # forever unless something sweeps them, so clear anything pointing at a rack
    # that no longer holds it
    live_racks = {entry["rack"]["id"] for entry in index}
    for config in store.list_records(org_id, "configurations"):
        claimed = _norm(config.get("rack_id"))
        if not claimed:
            continue
        if config["id"] in touched:
            continue
        if claimed in live_racks:
            continue
        clear_config(store, org_id, config["id"])
        cleared += 1

    store.log_activity(
        actor, "sync", "racks", org_id, org_id, "rack links re-synced",
        {"configurations_updated": applied, "stamps_cleared": cleared},
    )
    return {
        "racks": len(index),
        "configurations_updated": applied,
        "stamps_cleared": cleared,
    }


# ---------------------------------------------------------------------------
# the page view
# ---------------------------------------------------------------------------
def rack_context(store, org_id: str, config_id: Any) -> dict | None:
    """Everything a configuration's page needs to describe its physical life.

    Returns ``None`` when the configuration has no rack connection at all, so the
    template can render a "not in a rack" call to action instead of an empty card.
    """
    config_id = _norm(config_id)
    if not config_id:
        return None

    facts = _facts_for(_rack_index(store, org_id), config_id)
    rack = facts.get("rack")
    device = facts.get("device")
    host = facts.get("host")
    if not rack:
        return None

    from .racks import LINK_KINDS, vlan_colour

    cables = facts.get("cables") or []
    by_id = {}
    if device:
        by_id = {d["id"]: d for d in _entry_devices(store, org_id, rack["id"])}

    # annotate each cable with the friendly names and colour the elevation uses
    decorated = []
    for link in cables:
        kind = LINK_KINDS.get(link.get("kind") or "copper", LINK_KINDS["copper"])
        decorated.append(
            {
                **link,
                "from_label": (by_id.get(link.get("from_device")) or {}).get("label", ""),
                "to_label": (by_id.get(link.get("to_device")) or {}).get("label", ""),
                "colour": vlan_colour(link.get("vlan_id"), link.get("network_name", "")),
                "media": kind.get("label", "Copper"),
            }
        )

    # Which of this device's ports carry a cable. A link may reference a port by
    # its id (`p1`) or by the name the operator reads off the faceplate
    # (`Gi1/0/1`), so match against both.
    ports = []
    used = 0
    if device:
        for port in device.get("ports") or []:
            keys = {str(port.get("id") or ""), str(port.get("name") or "")} - {""}
            link = next(
                (
                    item
                    for item in decorated
                    if keys & {str(item.get("from_port") or ""), str(item.get("to_port") or "")}
                ),
                None,
            )
            if link:
                used += 1
            ports.append({"port": port, "cable": link})

    guests = []
    for child in facts.get("guests") or []:
        guests.append(
            {
                **child,
                "configuration_id": _norm(child.get("configuration_id")),
            }
        )

    return {
        "rack": rack,
        "device": device,
        "host": host,
        "ports": ports,
        "cables": decorated,
        "guests": guests,
        "summary": {
            "ports_total": len(ports),
            "ports_used": used,
            "ports_free": max(0, len(ports) - used),
            "cables": len(decorated),
            "guests": len(guests),
        },
    }


def _entry_devices(store, org_id: str, rack_id: str) -> list[dict]:
    from .racks import Racks

    try:
        return Racks(store).list_devices(org_id, rack_id)
    except (NotFound, OSError, ValueError):
        return []
