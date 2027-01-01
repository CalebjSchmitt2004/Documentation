"""Rack layout editor routes.

The data model lives in :mod:`app.racks`, which owns validation and
persistence. Everything here is a thin adapter: form parsing, placement
helpers, and turning :class:`RackError` into a flash message (or a JSON error
for the drag handler) rather than a 500.

Two conventions worth knowing before reading on:

* **U1 is at the bottom.** ``Racks.elevation()`` hands rows back top-down so
  the renderer can loop in DOM order; every calculation here uses the storage
  convention, where ``unit`` is the *lowest* U a device occupies.
* **A device is decoration unless it carries a ``configuration_id``.** Only
  config-backed devices stamp ``rack_id`` / ``rack_unit`` back onto the
  configuration, so a blanking panel never invents an asset.
"""

from __future__ import annotations

from typing import Any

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
    url_for,
)

from .racks import (
    CHILD_KINDS,
    DEVICE_TYPES,
    LINK_KINDS,
    RackError,
    Racks,
    device_type_meta,
    ports_for_type,
)
from .storage import NotFound

bp = Blueprint("racks", __name__)

#: Configuration types that read as a physical box, mapped onto the palette's
#: device types. Anything unmapped lands on "Other" rather than guessing.
CONFIG_DEVICE_TYPE = {
    "server": "Server / controller",
    "switch": "Switch",
    "router": "Router",
    "firewall": "Firewall",
    "nas": "Storage",
    "access point": "Access point",
    "printer": "Other",
    "workstation": "Other",
}

#: Types that get clickable ports. Blanks, cable managers and power gear have
#: nothing to patch, so ports there would be noise.
PORTED_TYPES = {
    "Switch",
    "Patch panel",
    "Patchbox",
    "Router",
    "Firewall",
    "Gateway / console",
    "Server / controller",
    "Storage",
    "NVR",
    "Access point",
}


# ---------------------------------------------------------------------------
# plumbing
# ---------------------------------------------------------------------------
def store():
    return current_app.extensions["store"]


def racks() -> Racks:
    return Racks(store())


def actor() -> str:
    return getattr(g, "username", "system")


def _org_or_404(org_id: str) -> dict:
    from .views import require_org_access

    return require_org_access(org_id)


def _rack_or_404(org_id: str, rack_id: str) -> dict:
    try:
        return racks().get_rack(org_id, rack_id)
    except NotFound:
        abort(404)


def _view_url(org_id: str, rack_id: str, **extra: Any) -> str:
    return url_for("racks.rack_view", org_id=org_id, rack_id=rack_id, **extra)


def _back(org_id: str, rack_id: str, **extra: Any):
    """Return to the editor, keeping whatever the user was looking at.

    ``extra`` wins over the posted values, so a handler that knows exactly which
    device it touched can say so even when the form carried no ``device`` field.
    """
    params = {
        key: request.form.get(key) for key in ("device", "link") if request.form.get(key)
    }
    params.update({key: value for key, value in extra.items() if value})
    return redirect(_view_url(org_id, rack_id, **params))


# ---------------------------------------------------------------------------
# placement helpers (public API only — app/racks.py stays untouched)
# ---------------------------------------------------------------------------
def _occupancy(org_id: str, rack_id: str) -> dict[str, set[int]]:
    """Which U numbers are taken on each face, full-depth devices on both."""
    front: set[int] = set()
    back: set[int] = set()
    for device in racks().list_devices(org_id, rack_id):
        base = int(device.get("unit") or 1)
        units = set(range(base, base + int(device.get("height") or 1)))
        if device.get("full_depth"):
            front |= units
            back |= units
        elif str(device.get("face") or "Front").lower() == "back":
            back |= units
        else:
            front |= units
    return {"front": front, "back": back}


def _first_free_unit(
    org_id: str, rack_id: str, rack: dict, face: str = "Front", height: int = 1
) -> int:
    """Lowest U the device fits in, counting up from the bottom.

    New gear lands on the bottom rail the way it does in a real rack when you
    have not decided yet; the palette's popover lets the user override it.
    """
    top = racks().rack_height(rack)
    taken = _occupancy(org_id, rack_id)["back" if str(face).lower() == "back" else "front"]
    span = max(1, int(height))
    for unit in range(1, top - span + 2):
        if not taken & set(range(unit, unit + span)):
            return unit
    return max(1, top - span + 1)


def _device_height(device_type: str, requested: Any = None) -> int:
    if requested not in (None, ""):
        try:
            return max(1, min(10, int(float(requested))))
        except (TypeError, ValueError):
            pass
    for entry in DEVICE_TYPES:
        if entry["name"] == device_type:
            return int(entry.get("height") or 1)
    return 1


def _device_type_for_config(config: dict) -> str:
    key = str(config.get("configuration_type") or "").strip().lower()
    return CONFIG_DEVICE_TYPE.get(key, "Other")


def _ports_for(device_type: str, config: dict | None = None) -> list[dict]:
    if device_type not in PORTED_TYPES:
        return []
    count = None
    if config:
        try:
            if config.get("port_count"):
                count = max(1, min(48, int(float(config["port_count"]))))
        except (TypeError, ValueError):
            count = None
    return ports_for_type(device_type, count)


def _ports_in_use(devices: list[dict], links: list[dict]) -> list[str]:
    """Every port id and name that a cable touches on this rack."""
    used: set[str] = set()
    by_id = {d["id"]: d for d in devices}
    for link in links:
        for side, port_key in (("from_device", "from_port"), ("to_device", "to_port")):
            device = by_id.get(str(link.get(side) or ""))
            raw = str(link.get(port_key) or "")
            if not raw:
                continue
            used.add(raw)
            for port in (device or {}).get("ports") or []:
                if str(port.get("id")) == raw:
                    used.add(str(port.get("name") or raw))
    return sorted(used)


def _config_brief(config: dict) -> dict:
    """A palette row: enough to identify the asset and colour its swatch."""
    device_type = _device_type_for_config(config)
    return {
        "id": config["id"],
        "label": str(config.get("name") or config["id"]),
        "device_type": device_type,
        "colour": device_type_meta(device_type)["colour"],
        "sub": " · ".join(
            filter(
                None,
                [
                    str(config.get("configuration_type") or ""),
                    str(config.get("primary_ip") or ""),
                    str(config.get("serial_number") or ""),
                ],
            )
        ),
    }


def _sync_config_placement(org_id: str, rack: dict, device: dict) -> None:
    """Stamp the rack position onto the configuration behind a device.

    The configuration detail page grows a "Rack position" card from this, so
    the two never disagree about where a box physically is.
    """
    config_id = str(device.get("configuration_id") or "")
    if not config_id:
        return
    wanted = {
        "rack_id": rack["id"],
        "rack_unit": int(device.get("unit") or 1),
        "rack_face": str(device.get("face") or "Front"),
        "rack_height": int(device.get("height") or 1),
    }
    try:
        current = store().get_record(org_id, "configurations", config_id)
    except NotFound:
        return
    if all(str(current.get(key) or "") == str(value) for key, value in wanted.items()):
        return
    try:
        store().update_record(org_id, "configurations", config_id, wanted, actor())
    except (NotFound, OSError):
        pass


def _clear_config_placement(org_id: str, config_id: str) -> None:
    if not config_id:
        return
    try:
        current = store().get_record(org_id, "configurations", config_id)
    except NotFound:
        return
    if not current.get("rack_id"):
        return
    try:
        store().update_record(
            org_id,
            "configurations",
            config_id,
            {"rack_id": "", "rack_unit": "", "rack_face": "", "rack_height": ""},
            actor(),
        )
    except (NotFound, OSError):
        pass


def _networks(org_id: str) -> list[dict]:
    """Network/VLAN choices for the cable form, de-duplicated.

    A subnet and its Network record are the same fact seen from two sides
    (app/netsync.py keeps them joined), so listing both would show every network
    twice in the picker. Networks come first and own the entry; a subnet is only
    listed when it has no network behind it yet — legacy data from before the
    two were linked, which is exactly the case worth surfacing.
    """
    out: list[dict] = []
    claimed_cidrs: set[str] = set()

    for network in store().list_records(org_id, "networks"):
        cidr = str(network.get("subnet") or "").strip()
        if cidr:
            claimed_cidrs.add(cidr)
        out.append(
            {
                "id": network["id"],
                "name": str(network.get("name") or ""),
                "vlan": str(network.get("vlan_id") or ""),
                "subnet": cidr,
                "source": "network",
            }
        )

    try:
        from .ipam import Ipam

        for subnet in Ipam(store()).list_subnets(org_id):
            cidr = str(subnet.get("network") or "").strip()
            if cidr and cidr in claimed_cidrs:
                continue          # already represented by its Network record
            out.append(
                {
                    "id": subnet["id"],
                    "name": str(subnet.get("name") or cidr or ""),
                    "vlan": str(subnet.get("vlan") or ""),
                    "subnet": cidr,
                    "source": "subnet",
                }
            )
    except Exception:  # IPAM is optional; a broken file must not break racks
        pass

    # A network without a VLAN still belongs in the list (a cable can be tagged
    # to it by name), but an entry with neither VLAN nor name is noise.
    return [n for n in out if n["name"] or n["vlan"]]


def _port_map(devices: list[dict], links: list[dict]) -> tuple[dict, list[dict]]:
    """Port squares coloured by the VLAN of the cable plugged into them."""
    colours: dict[str, dict[str, str]] = {}
    for link in links:
        colour = link.get("colour") or ""
        pairs = (("from", link.get("from_device_obj")), ("to", link.get("to_device_obj")))
        for side, device in pairs:
            if not device:
                continue
            want = link.get(f"{side}_port")
            if not want:
                continue
            for port in device.get("ports") or []:
                if want in (port.get("id"), port.get("name")):
                    colours.setdefault(device["id"], {})[port["id"]] = colour
                    break
    return colours, devices


# ---------------------------------------------------------------------------
# pages
# ---------------------------------------------------------------------------
@bp.get("/o/<org_id>/racks/overview")
def rack_overview(org_id: str):
    """Every rack in the org, with a thumbnail and a utilisation bar."""
    org = _org_or_404(org_id)
    api = racks()
    overview = api.org_overview(org_id)
    for row in overview["racks"]:
        try:
            row["elevation"] = api.elevation(org_id, row["id"])
        except NotFound:
            row["elevation"] = None
    return render_template(
        "rack_overview.html",
        page="racks",
        org=org,
        overview=overview,
        collection="racks",
    )


@bp.get("/o/<org_id>/racks/<rack_id>/view")
def rack_view(org_id: str, rack_id: str):
    org = _org_or_404(org_id)
    rack = _rack_or_404(org_id, rack_id)
    api = racks()

    elevation = api.elevation(org_id, rack_id)
    summary = api.rack_summary(org_id, rack)
    devices = list(elevation["devices"])
    links = list(elevation["links"])

    # Palette: configurations in this org that are not already mounted. A rack
    # documents what is *in* it, so showing mounted gear here would be noise.
    mounted = {str(d.get("configuration_id") or "") for d in devices} - {""}
    groups: dict[str, list[dict]] = {}
    for config in store().list_records(org_id, "configurations"):
        if config["id"] in mounted:
            continue
        kind = str(config.get("configuration_type") or "Unclassified")
        groups.setdefault(kind, []).append(_config_brief(config))
    palette = [
        {"type": kind, "entries": sorted(entries, key=lambda e: e["label"].lower())}
        for kind, entries in sorted(groups.items())
    ]

    port_colours, _ = _port_map(devices, links)
    by_id = {d["id"]: d for d in devices}

    # Cables grouped by device, for the inspector's per-device cable list.
    links_by_device: dict[str, list[dict]] = {}
    for link in links:
        for key in ("from_device", "to_device"):
            device_id = str(link.get(key) or "")
            if device_id:
                links_by_device.setdefault(device_id, []).append(link)

    port_options: list[dict] = []
    for device in devices:
        for port in device.get("ports") or []:
            port_options.append(
                {
                    "id": port.get("id"),
                    "name": port.get("name") or port.get("id"),
                    "device": device["id"],
                    "device_label": device.get("label") or device["id"],
                }
            )

    return render_template(
        "rack_view.html",
        page="racks",
        org=org,
        collection="racks",
        rack=rack,
        elevation=elevation,
        summary=summary,
        devices=devices,
        links=links,
        by_id=by_id,
        device_palette=palette,
        device_types=DEVICE_TYPES,
        link_kinds=LINK_KINDS,
        child_kinds=CHILD_KINDS,
        configs=[_config_brief(c) for c in store().list_records(org_id, "configurations")],
        networks=_networks(org_id),
        port_colours=port_colours,
        # Ports that currently carry a cable, by id *and* by name, because a
        # link may reference either. The port-count control refuses to drop one
        # of these.
        ports_used_ids=_ports_in_use(devices, links),
        links_by_device=links_by_device,
        port_options=port_options,
        palette_total=sum(len(group["entries"]) for group in palette),
        next_free=_first_free_unit(org_id, rack_id, rack),
        selected_device=request.args.get("device", ""),
        selected_link=request.args.get("link", ""),
    )


# ---------------------------------------------------------------------------
# devices
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/racks/<rack_id>/devices")
def device_add(org_id: str, rack_id: str):
    rack = _rack_or_404(org_id, rack_id)
    form = request.form
    api = racks()
    devices = api.list_devices(org_id, rack_id)

    duplicate = str(form.get("duplicate") or "").strip()
    configuration_id = str(form.get("configuration_id") or "").strip()
    device_type = str(form.get("device_type") or "").strip()
    label = str(form.get("label") or "").strip()
    config: dict | None = None
    source: dict | None = None

    if duplicate:
        source = next((d for d in devices if d.get("id") == duplicate), None)
        if not source:
            flash("That device is no longer on this rack.", "error")
            return _back(org_id, rack_id)
        device_type = source.get("device_type") or "Other"
        label = f"{source.get('label') or 'Device'} copy"
        configuration_id = ""  # a copy is decoration until linked on purpose
    elif configuration_id:
        try:
            config = store().get_record(org_id, "configurations", configuration_id)
        except NotFound:
            flash("That configuration no longer exists.", "error")
            return _back(org_id, rack_id)
        if configuration_id in {str(d.get("configuration_id") or "") for d in devices}:
            flash(f"{config.get('name')} is already on this rack.", "info")
            return _back(org_id, rack_id)
        device_type = device_type or _device_type_for_config(config)
        label = label or str(config.get("name") or "Device")

    device_type = device_type or "Other"
    requested_height = form.get("height")
    if not requested_height and source:
        requested_height = source.get("height")
    height = _device_height(device_type, requested_height)
    face = str(form.get("face") or "Front")
    if face not in ("Front", "Back"):
        face = "Front"

    unit = str(form.get("unit") or "").strip()
    if unit in ("", "next"):
        wanted_unit = _first_free_unit(org_id, rack_id, rack, face, height)
    else:
        try:
            wanted_unit = int(float(unit))
        except (TypeError, ValueError):
            wanted_unit = _first_free_unit(org_id, rack_id, rack, face, height)

    # A duplicate keeps the ports it was copied with; anything else gets the
    # stock port set for its type, which is what makes a switch immediately
    # cableable without a second step.
    ports = (source.get("ports") or []) if source else _ports_for(device_type, config)

    data = {
        "configuration_id": configuration_id,
        "label": label or device_type,
        "device_type": device_type,
        "unit": wanted_unit,
        "height": height,
        "face": face,
        "full_depth": bool(form.get("full_depth")) and not source,
        "notes": "",
        "ports": ports,
    }

    try:
        device = api.add_device(org_id, rack_id, data, actor())
    except RackError as exc:
        flash(str(exc), "error")
        return _back(org_id, rack_id)
    except (NotFound, OSError) as exc:
        flash(f"Could not add that device: {exc}", "error")
        return _back(org_id, rack_id)

    if source:
        for child in source.get("children") or []:
            try:
                api.add_child(
                    org_id,
                    rack_id,
                    device["id"],
                    {
                        key: child.get(key)
                        for key in ("label", "kind", "ip", "configuration_id", "notes")
                    },
                    actor(),
                )
            except (NotFound, RackError):
                continue

    if config:
        _sync_config_placement(org_id, rack, device)

    flash(
        f"{device.get('label')} added at U{device.get('unit')}"
        f"–U{int(device['unit']) + int(device['height']) - 1}.",
        "success",
    )
    return redirect(_view_url(org_id, rack_id, device=device["id"]))


@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>")
def device_update(org_id: str, rack_id: str, device_id: str):
    rack = _rack_or_404(org_id, rack_id)
    form = request.form
    api = racks()
    before = api.get_device(org_id, rack_id, device_id)
    if not before:
        flash("That device is no longer on this rack.", "error")
        return _back(org_id, rack_id)

    linked_id = str(form.get("configuration_id") or "")
    linked_config: dict | None = None
    if linked_id:
        try:
            linked_config = store().get_record(org_id, "configurations", linked_id)
        except NotFound:
            linked_config = None

    label = str(form.get("label") or before.get("label") or "Device").strip()[:80]

    # Attaching or swapping a configuration adopts its name, so the rack label
    # matches the asset record instead of drifting from it. A label the user
    # typed by hand is kept — only a blank one, or the previous configuration's
    # name, is replaced.
    if linked_config and linked_id != str(before.get("configuration_id") or ""):
        config_name = str(linked_config.get("name") or "").strip()
        previous_name = ""
        try:
            previous = store().get_record(
                org_id, "configurations", str(before.get("configuration_id") or "")
            )
            previous_name = str(previous.get("name") or "").strip()
        except NotFound:
            previous_name = ""
        if config_name and (not label or label in ("Device", previous_name)):
            label = config_name[:80]

    patch: dict[str, Any] = {
        "label": label,
        "device_type": (
            str(form.get("device_type") or "")
            or (_device_type_for_config(linked_config) if linked_config else "")
            or before.get("device_type")
            or "Other"
        ),
        "notes": str(form.get("notes") or ""),
        "face": str(form.get("face") or before.get("face") or "Front"),
        "full_depth": bool(form.get("full_depth")),
        "configuration_id": linked_id,
    }
    if form.get("unit") not in (None, ""):
        patch["unit"] = form.get("unit")
    if form.get("height") not in (None, ""):
        patch["height"] = form.get("height")

    try:
        device = api.update_device(org_id, rack_id, device_id, patch, actor())
    except RackError as exc:
        flash(str(exc), "error")
        return redirect(_view_url(org_id, rack_id, device=device_id))
    except (NotFound, OSError) as exc:
        flash(f"Could not save that device: {exc}", "error")
        return redirect(_view_url(org_id, rack_id, device=device_id))

    # A relinked device releases the configuration it used to stand for.
    if before.get("configuration_id") != device.get("configuration_id"):
        _clear_config_placement(org_id, str(before.get("configuration_id") or ""))
    _sync_config_placement(org_id, rack, device)

    flash(f"{device.get('label')} saved.", "success")
    return redirect(_view_url(org_id, rack_id, device=device_id))


@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>/ports")
def device_ports(org_id: str, rack_id: str, device_id: str):
    """Regenerate a device's port list.

    Reducing the count is the interesting case: a cable plugged into port 23 must
    not silently disappear because somebody typed 8. We refuse and name the ports
    in use, which is predictable — the alternative (quietly dropping a patched
    port) would corrupt the cabling record.
    """
    _rack_or_404(org_id, rack_id)
    api = racks()
    device = api.get_device(org_id, rack_id, device_id)
    if not device:
        flash("That device is no longer on this rack.", "error")
        return _back(org_id, rack_id)

    from .racks import MAX_PORTS, ports_for_type

    raw = str(request.form.get("port_count") or "").strip()
    inherit = str(request.form.get("inherit") or "") == "1"

    if inherit:
        try:
            config = store().get_record(org_id, "configurations", device.get("configuration_id") or "")
        except NotFound:
            config = None
        if not config:
            flash("This device has no linked configuration to inherit a port count from.", "error")
            return _back(org_id, rack_id, device=device_id)
        raw = str(config.get("port_count") or "").strip()

    try:
        wanted = int(float(raw))
    except (TypeError, ValueError):
        flash("Give a port count between 1 and 48.", "error")
        return _back(org_id, rack_id, device=device_id)

    wanted = max(1, min(wanted, MAX_PORTS))
    current = device.get("ports") or []

    # which ports does a cable currently occupy?
    links = api.list_links(org_id, rack_id)
    used_ids = set()
    for link in links:
        if link.get("from_device") == device_id and link.get("from_port"):
            used_ids.add(link["from_port"])
        if link.get("to_device") == device_id and link.get("to_port"):
            used_ids.add(link["to_port"])

    if wanted < len(current):
        dropped = current[wanted:]
        busy = [p for p in dropped if p.get("id") in used_ids or p.get("name") in used_ids]
        if busy:
            names = ", ".join(str(p.get("name") or p.get("id")) for p in busy)
            flash(
                f"Port{'s' if len(busy) > 1 else ''} {names} "
                f"{'are' if len(busy) > 1 else 'is'} in use — disconnect "
                f"{'them' if len(busy) > 1 else 'it'} first.",
                "error",
            )
            return _back(org_id, rack_id, device=device_id)

    ports = ports_for_type(device.get("device_type") or "Other", wanted)
    api.update_device(org_id, rack_id, device_id, {
        "ports": ports,
        "ports_inherit": inherit,
    }, actor())
    flash(
        f"{device.get('label')} now has {wanted} port{'s' if wanted != 1 else ''}"
        + (" (inherited from its configuration)." if inherit else "."),
        "success",
    )
    return _back(org_id, rack_id, device=device_id)


@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>/move")
def device_move(org_id: str, rack_id: str, device_id: str):
    """JSON, because the drag has to be able to revert in place."""
    _rack_or_404(org_id, rack_id)
    payload = request.get_json(silent=True) or request.form or {}
    patch: dict[str, Any] = {}
    if payload.get("unit") not in (None, ""):
        patch["unit"] = payload.get("unit")
    face = str(payload.get("face") or "")
    if face in ("Front", "Back"):
        patch["face"] = face
    if not patch:
        return jsonify({"ok": False, "error": "Nothing to move."})

    try:
        device = racks().update_device(org_id, rack_id, device_id, patch, actor())
    except RackError as exc:
        return jsonify({"ok": False, "error": str(exc)})
    except (NotFound, OSError) as exc:
        return jsonify({"ok": False, "error": f"That device could not be moved: {exc}"})

    if patch.get("face"):
        _sync_config_placement(org_id, _rack_or_404(org_id, rack_id), device)
    return jsonify(
        {
            "ok": True,
            "unit": int(device["unit"]),
            "height": int(device["height"]),
            "face": device.get("face") or "Front",
        }
    )


@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>/delete")
def device_delete(org_id: str, rack_id: str, device_id: str):
    _rack_or_404(org_id, rack_id)
    api = racks()
    device = api.get_device(org_id, rack_id, device_id)
    if not device:
        flash("That device is no longer on this rack.", "error")
        return _back(org_id, rack_id)
    try:
        api.remove_device(org_id, rack_id, device_id, actor())
    except (NotFound, RackError, OSError) as exc:
        flash(f"Could not remove that device: {exc}", "error")
        return _back(org_id, rack_id)
    _clear_config_placement(org_id, str(device.get("configuration_id") or ""))
    flash(f"{device.get('label')} removed from the rack.", "success")
    return redirect(_view_url(org_id, rack_id))


# ---------------------------------------------------------------------------
# children (VMs / containers / services)
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>/children")
def child_add(org_id: str, rack_id: str, device_id: str):
    _rack_or_404(org_id, rack_id)
    form = request.form
    kind = str(form.get("kind") or "vm")
    if kind not in {entry["name"] for entry in CHILD_KINDS}:
        kind = "vm"
    data = {
        "label": str(form.get("label") or "").strip() or kind.upper(),
        "kind": kind,
        "ip": str(form.get("ip") or "").strip(),
        "configuration_id": str(form.get("configuration_id") or ""),
        "notes": str(form.get("notes") or ""),
    }
    try:
        child = racks().add_child(org_id, rack_id, device_id, data, actor())
    except (NotFound, RackError, OSError) as exc:
        flash(f"Could not add that child: {exc}", "error")
        return redirect(_view_url(org_id, rack_id, device=device_id))
    flash(f"{child.get('label')} added to the device.", "success")
    return redirect(_view_url(org_id, rack_id, device=device_id))


@bp.post("/o/<org_id>/racks/<rack_id>/devices/<device_id>/children/<child_id>/delete")
def child_delete(org_id: str, rack_id: str, device_id: str, child_id: str):
    _rack_or_404(org_id, rack_id)
    try:
        racks().remove_child(org_id, rack_id, device_id, child_id, actor())
    except (NotFound, RackError, OSError) as exc:
        flash(f"Could not remove that child: {exc}", "error")
        return redirect(_view_url(org_id, rack_id, device=device_id))
    flash("Child removed.", "success")
    return redirect(_view_url(org_id, rack_id, device=device_id))


# ---------------------------------------------------------------------------
# cables
# ---------------------------------------------------------------------------
@bp.post("/o/<org_id>/racks/<rack_id>/links")
def link_add(org_id: str, rack_id: str):
    _rack_or_404(org_id, rack_id)
    form = request.form
    network_id = str(form.get("network_id") or "")
    network_name = str(form.get("network_name") or "")
    vlan_id = str(form.get("vlan_id") or "")

    # A picked network supplies the VLAN *and* the display name. The form does
    # this live in the browser, but repeating it here means a request with JS off
    # (or a scripted POST) still records a correctly tagged cable.
    if network_id:
        for network in _networks(org_id):
            if network["id"] == network_id:
                network_name = network_name or network["name"]
                vlan_id = vlan_id or network["vlan"]
                break

    data = {
        "from_device": str(form.get("from_device") or ""),
        "from_port": str(form.get("from_port") or ""),
        "to_device": str(form.get("to_device") or ""),
        "to_port": str(form.get("to_port") or ""),
        "vlan_id": vlan_id,
        "network_id": network_id,
        "network_name": network_name,
        "kind": str(form.get("kind") or "copper"),
        "label": str(form.get("label") or ""),
        "notes": str(form.get("notes") or ""),
    }
    try:
        link = racks().add_link(org_id, rack_id, data, actor())
    except (RackError, NotFound, OSError) as exc:
        flash(str(exc), "error")
        return _back(org_id, rack_id)
    flash(
        f"Cable {link.get('from_label') or 'device'} → "
        f"{link.get('to_label') or 'outside the rack'} added.",
        "success",
    )
    return redirect(_view_url(org_id, rack_id, link=link["id"]))


@bp.post("/o/<org_id>/racks/<rack_id>/links/<link_id>")
def link_update(org_id: str, rack_id: str, link_id: str):
    _rack_or_404(org_id, rack_id)
    form = request.form
    patch = {
        key: str(form.get(key) if form.get(key) is not None else "")
        for key in (
            "from_port",
            "to_port",
            "to_device",
            "vlan_id",
            "network_id",
            "network_name",
            "kind",
            "label",
            "notes",
        )
        if key in form
    }
    if patch.get("kind") and patch["kind"] not in LINK_KINDS:
        patch["kind"] = "copper"
    try:
        racks().update_link(org_id, rack_id, link_id, patch, actor())
    except (NotFound, RackError, OSError) as exc:
        flash(f"Could not save that cable: {exc}", "error")
        return redirect(_view_url(org_id, rack_id, link=link_id))
    flash("Cable saved.", "success")
    return redirect(_view_url(org_id, rack_id, link=link_id))


@bp.post("/o/<org_id>/racks/<rack_id>/links/<link_id>/delete")
def link_delete(org_id: str, rack_id: str, link_id: str):
    _rack_or_404(org_id, rack_id)
    try:
        racks().remove_link(org_id, rack_id, link_id, actor())
    except (NotFound, RackError, OSError) as exc:
        flash(f"Could not remove that cable: {exc}", "error")
        return _back(org_id, rack_id)
    flash("Cable removed.", "success")
    return redirect(_view_url(org_id, rack_id))
