"""Physical rack documentation: racks, mounted devices, ports, cables, VMs.

Scope, deliberately
-------------------
This documents **parent connections with VLAN tags**, not full port-level
patching. A device on a rack knows which *uplink* it uses, which switch and
which network/VLAN it rides, and what runs on it (VMs, containers). That is
enough to answer "what is this and how is it connected"; it is not a cable
database with a row per patch lead.

Data model
----------
A *rack* is an ordinary ``racks`` record in the vault (name, location, height
in U). Its contents live in a sibling file::

    data/organizations/<org>/racks/<rack-id>.devices.json
    data/organizations/<org>/racks/<rack-id>.links.json

``devices.json``::

    {"rack_id": "...", "devices": [
      {"id": "rdev_...", "configuration_id": "cfg_...", "label": "SW01",
       "device_type": "Switch", "unit": 40, "height": 1, "face": "Front",
       "full_depth": false, "colour": "", "notes": "",
       "ports": [{"id": "p1", "name": "Gi1/0/1", "kind": "rj45"}],
       "children": [{"id": "vm_...", "label": "dc01", "kind": "vm",
                     "ip": "10.10.1.20", "configuration_id": "cfg_..."}]}
    ]}

``links.json``::

    {"rack_id": "...", "links": [
      {"id": "lnk_...", "from_device": "rdev_a", "from_port": "p1",
       "to_device": "rdev_b", "to_port": "p3",
       "vlan_id": "10", "network_id": "net_...", "network_name": "Core LAN",
       "kind": "copper", "label": "uplink", "notes": ""}
    ]}

Why a separate file rather than fields on the configuration: the same server
can be documented in Configurations *and* sit in a rack, and a rack's layout is
a property of the rack, not of the asset. Keeping it in one file per rack means
dragging a device rewrites one small JSON document.

VLAN colours
------------
Cables are coloured by VLAN so a rack reads at a glance. :func:`vlan_colour` is
deterministic — the same VLAN is the same colour on every rack and every reload
— and it never returns a colour that is invisible in either theme.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from .storage import NotFound, read_json, write_json
from .utils import iso, utcnow

#: Device types offered by the palette, with the icon and default height each
#: gets. Mirrors the categories a real rack holds, not just "server".
DEVICE_TYPES: list[dict[str, Any]] = [
    {"name": "Patch panel", "icon": "grid", "height": 1, "colour": "#64748b"},
    {"name": "Patchbox", "icon": "grid", "height": 1, "colour": "#475569"},
    {"name": "Switch", "icon": "network", "height": 1, "colour": "#1a73c9"},
    {"name": "Router", "icon": "network", "height": 1, "colour": "#7c3aed"},
    {"name": "Firewall", "icon": "shield", "height": 1, "colour": "#c02b2b"},
    {"name": "Gateway / console", "icon": "lock", "height": 1, "colour": "#0891b2"},
    {"name": "Server / controller", "icon": "server", "height": 1, "colour": "#1e874b"},
    {"name": "Storage", "icon": "layers", "height": 2, "colour": "#b45309"},
    {"name": "UPS / power backup", "icon": "activity", "height": 2, "colour": "#f08c1e"},
    {"name": "PDU", "icon": "activity", "height": 1, "colour": "#a16207"},
    {"name": "NVR", "icon": "monitor", "height": 1, "colour": "#0f766e"},
    {"name": "Shelf / blank", "icon": "grid", "height": 1, "colour": "#94a3b8"},
    {"name": "Cable manager", "icon": "menu", "height": 1, "colour": "#cbd5e1"},
    {"name": "Access point", "icon": "wifi", "height": 1, "colour": "#0891b2"},
    {"name": "Wall outlet / floor box", "icon": "grid", "height": 1, "colour": "#94a3b8"},
    {"name": "Other", "icon": "box", "height": 1, "colour": "#74848f"},
]

DEVICE_TYPE_INDEX = {d["name"]: d for d in DEVICE_TYPES}

#: Cable media. Colour comes from the VLAN, this sets how the line is drawn.
LINK_KINDS = {
    "copper": {"label": "Copper", "dashed": False, "width": 2.4},
    "fibre": {"label": "Fibre", "dashed": False, "width": 2.8},
    "dac": {"label": "DAC", "dashed": False, "width": 3.2},
    "virtual": {"label": "Virtual (host ↔ VM)", "dashed": True, "width": 1.6},
    "power": {"label": "Power", "dashed": True, "width": 2.0},
}

CHILD_KINDS = [
    {"name": "vm", "label": "VM", "icon": "monitor"},
    {"name": "container", "label": "Container", "icon": "box"},
    {"name": "service", "label": "Service", "icon": "layers"},
]

#: Types that get clickable ports. Blanks, cable managers and power gear have
#: nothing to patch, so a port count there would be noise. Lives here rather
#: than in the view because both the rack editor and the configuration page
#: need the same answer to "can this be patched?".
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

#: Upper bound for the port-count control. A 48-port access switch is the
#: biggest thing anybody patches by hand; beyond that it is a chassis.
MAX_PORTS = 48

#: Fallback cable colours, indexed by ``vlan % len``. Chosen to stay legible on
#: both the light and dark surfaces this app ships.
VLAN_PALETTE = [
    "#1a73c9",  # blue
    "#1e874b",  # green
    "#f08c1e",  # orange
    "#7c3aed",  # violet
    "#c02b2b",  # red
    "#0891b2",  # cyan
    "#a21caf",  # magenta
    "#b45309",  # amber
    "#0f766e",  # teal
    "#4f46e5",  # indigo
    "#db2777",  # pink
    "#65a30d",  # lime
]

#: Named VLANs get a stable colour from their name when no VLAN ID is set.
UNTAGGED_COLOUR = "#94a3b8"


def vlan_colour(vlan: Any, name: str = "") -> str:
    """A stable colour for a VLAN, on every rack and every reload."""
    text = str(vlan or "").strip()
    if text.isdigit():
        return VLAN_PALETTE[int(text) % len(VLAN_PALETTE)]
    if text:
        digest = hashlib.sha1(text.encode("utf-8")).digest()
        return VLAN_PALETTE[digest[0] % len(VLAN_PALETTE)]
    if name:
        digest = hashlib.sha1(name.encode("utf-8")).digest()
        return VLAN_PALETTE[digest[0] % len(VLAN_PALETTE)]
    return UNTAGGED_COLOUR


def device_type_meta(name: str) -> dict:
    return DEVICE_TYPE_INDEX.get(name) or DEVICE_TYPE_INDEX["Other"]


def new_child_id() -> str:
    return f"rchild_{utcnow().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def new_device_id() -> str:
    return f"rdev_{utcnow().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


def new_link_id() -> str:
    return f"lnk_{utcnow().strftime('%Y%m%d%H%M%S')}_{secrets.token_hex(3)}"


class RackError(ValueError):
    """A rack edit that cannot be performed as asked."""



def _stock_ports_for(device_type: str, configuration_id: Any, store, org_id: str) -> list[dict]:
    """The default port set for a device type, honouring a linked config.

    A Switch with a linked configuration whose Port Count is 16 should arrive
    with 16 ports, not 24 — that is the number the operator already documented.
    """
    count = None
    config_id = str(configuration_id or "").strip()
    if config_id:
        try:
            config = store.get_record(org_id, "configurations", config_id)
        except NotFound:
            config = None
        if config and config.get("port_count"):
            try:
                count = max(1, min(int(float(config["port_count"])), MAX_PORTS))
            except (TypeError, ValueError):
                count = None
    return ports_for_type(device_type, count)


class Racks:
    """Rack layout persistence on top of the file vault."""

    def __init__(self, store):
        self.store = store

    # ------------------------------------------------------------------
    # paths
    # ------------------------------------------------------------------
    def _dir(self, org_id: str):
        return self.store.coll_dir(org_id, "racks")

    def _devices_path(self, org_id: str, rack_id: str):
        return self._dir(org_id) / f"{rack_id}.devices.json"

    def _links_path(self, org_id: str, rack_id: str):
        return self._dir(org_id) / f"{rack_id}.links.json"

    def _empty_devices(self) -> dict:
        return {"rack_id": "", "devices": []}

    def _empty_links(self) -> dict:
        return {"rack_id": "", "links": []}

    # ------------------------------------------------------------------
    # racks
    # ------------------------------------------------------------------
    def list_racks(self, org_id: str) -> list[dict]:
        return self.store.list_records(org_id, "racks")

    def get_rack(self, org_id: str, rack_id: str) -> dict:
        return self.store.get_record(org_id, "racks", rack_id)

    def rack_height(self, rack: dict) -> int:
        try:
            height = int(float(rack.get("u_height") or 42))
        except (TypeError, ValueError):
            height = 42
        return max(1, min(height, 100))

    # ------------------------------------------------------------------
    # devices
    # ------------------------------------------------------------------
    def list_devices(self, org_id: str, rack_id: str) -> list[dict]:
        data = read_json(self._devices_path(org_id, rack_id), {}) or {}
        devices = data.get("devices", []) if isinstance(data, dict) else []
        out = []
        for device in devices:
            device.setdefault("id", new_device_id())
            device.setdefault("height", 1)
            device.setdefault("face", "Front")
            device.setdefault("ports", [])
            device.setdefault("children", [])
            device.setdefault("full_depth", False)
            # A device whose port count follows its configuration says so, so
            # the inspector can show the switch in the right position.
            device.setdefault("ports_inherit", False)
            meta = device_type_meta(device.get("device_type", "Other"))
            device.setdefault("device_type", "Other")
            # An explicit per-device colour wins; otherwise the type's colour.
            if not device.get("colour"):
                device["colour"] = meta["colour"]
            device["icon"] = meta["icon"]
            out.append(device)
        out.sort(key=lambda d: (-int(d.get("unit") or 0), str(d.get("label", "")).lower()))
        return out

    def _write_devices(self, org_id: str, rack_id: str, devices: list[dict]) -> None:
        write_json(
            self._devices_path(org_id, rack_id),
            {"rack_id": rack_id, "devices": devices, "updated_at": iso()},
        )

    def get_device(self, org_id: str, rack_id: str, device_id: str) -> dict | None:
        for device in self.list_devices(org_id, rack_id):
            if device.get("id") == device_id:
                return device
        return None

    def add_device(self, org_id: str, rack_id: str, data: dict, actor: str = "system") -> dict:
        rack = self.get_rack(org_id, rack_id)
        devices = self.list_devices(org_id, rack_id)
        device = {
            "id": data.get("id") or new_device_id(),
            "configuration_id": str(data.get("configuration_id") or ""),
            "label": str(data.get("label") or "Device").strip()[:80],
            "device_type": data.get("device_type") or "Other",
            "unit": 1,
            "height": max(1, int(data.get("height") or device_type_meta(data.get("device_type", "")).get("height", 1))),
            "face": data.get("face") or "Front",
            "full_depth": bool(data.get("full_depth")),
            "colour": str(data.get("colour") or ""),
            "notes": str(data.get("notes") or ""),
            # A device with no ports passed in gets the stock set for its type,
            # sized from its configuration's Port Count when one is linked. Without
            # this a switch arrived bare and could not be cabled until somebody
            # found the port-count control.
            "ports": _normalise_ports(
                data.get("ports")
                if data.get("ports") is not None
                else _stock_ports_for(data.get("device_type") or "Other",
                                      data.get("configuration_id"), self.store, org_id)
            ),
            "ports_inherit": bool(data.get("ports_inherit")),
            "children": [],
            "created_at": iso(),
            "created_by": actor,
        }
        device["unit"] = self._clamp_unit(rack, data.get("unit"), device["height"])
        self._assert_free(
            devices, device["unit"], device["height"], device["face"],
            full_depth=device["full_depth"],
        )
        devices.append(device)
        self._write_devices(org_id, rack_id, devices)
        self.store.log_activity(actor, "create", "rackdevices", device["id"], org_id, device["label"])
        _resync_devices(self.store, org_id, [device])
        return device

    def update_device(self, org_id: str, rack_id: str, device_id: str, patch: dict,
                      actor: str = "system") -> dict:
        rack = self.get_rack(org_id, rack_id)
        devices = self.list_devices(org_id, rack_id)
        for device in devices:
            if device.get("id") != device_id:
                continue
            height = device["height"]
            if "height" in patch and patch["height"]:
                height = max(1, int(patch["height"]))
            face = patch.get("face", device.get("face", "Front"))
            unit = self._clamp_unit(rack, patch.get("unit", device.get("unit")), height)
            depth = bool(patch.get("full_depth", device.get("full_depth")))
            moved = (
                unit != device.get("unit")
                or height != device["height"]
                or face != device.get("face")
            )
            # Turning the full-depth switch *on* is as much a placement change as
            # dragging the box: it claims the opposite face for this device's
            # whole span, so it has to be validated too. Doing this only inside
            # `if moved` let the slider overlap a back-mounted device silently.
            depth_changed = depth != bool(device.get("full_depth"))
            if moved or depth_changed:
                self._assert_free(
                    devices, unit, height, face, ignore=device_id, full_depth=depth,
                )
            device["unit"] = unit
            device["height"] = height
            device["face"] = face
            for key in ("label", "device_type", "configuration_id", "notes", "colour",
                        "ports_inherit"):
                if key in patch:
                    device[key] = patch[key]
            if "full_depth" in patch:
                device["full_depth"] = bool(patch["full_depth"])
            if "ports" in patch:
                device["ports"] = _normalise_ports(patch["ports"])
            meta = device_type_meta(device.get("device_type", "Other"))
            device["icon"] = meta["icon"]
            if not device.get("colour"):
                device["colour"] = meta["colour"]
            device["updated_at"] = iso()
            device["updated_by"] = actor
            self._write_devices(org_id, rack_id, devices)
            self.store.log_activity(actor, "update", "rackdevices", device_id, org_id,
                                    device.get("label", ""))
            _resync_devices(self.store, org_id, [device])
            return device
        raise NotFound(f"Device {device_id} not on this rack")

    def remove_device(self, org_id: str, rack_id: str, device_id: str,
                      actor: str = "system") -> None:
        devices = self.list_devices(org_id, rack_id)
        keep = [d for d in devices if d.get("id") != device_id]
        if len(keep) == len(devices):
            raise NotFound(f"Device {device_id} not on this rack")
        gone = next(d for d in devices if d.get("id") == device_id)
        self._write_devices(org_id, rack_id, keep)
        # a removed device takes its cables with it
        links = [l for l in self.list_links(org_id, rack_id)
                 if l.get("from_device") != device_id and l.get("to_device") != device_id]
        self._write_links(org_id, rack_id, links)
        self.store.log_activity(actor, "delete", "rackdevices", device_id, org_id, "")
        _resync_devices(self.store, org_id, [gone])

    # ------------------------------------------------------------------
    # children (VMs / containers / services on a host)
    # ------------------------------------------------------------------
    def add_child(self, org_id: str, rack_id: str, device_id: str, data: dict,
                  actor: str = "system") -> dict:
        devices = self.list_devices(org_id, rack_id)
        for device in devices:
            if device.get("id") != device_id:
                continue
            child = {
                "id": data.get("id") or new_child_id(),
                "label": str(data.get("label") or "VM").strip()[:80],
                "kind": data.get("kind") or "vm",
                "ip": str(data.get("ip") or ""),
                "configuration_id": str(data.get("configuration_id") or ""),
                "notes": str(data.get("notes") or ""),
            }
            device.setdefault("children", []).append(child)
            self._write_devices(org_id, rack_id, devices)
            self.store.log_activity(actor, "create", "rackdevices", device_id, org_id,
                                    f"{device.get('label')} / {child['label']}")
            # A VM documented as its own configuration learns which host it
            # runs on, so its page can say so without being touched.
            _resync_config(self.store, org_id, child.get("configuration_id"))
            return child
        raise NotFound(f"Device {device_id} not on this rack")

    def remove_child(self, org_id: str, rack_id: str, device_id: str, child_id: str,
                     actor: str = "system") -> None:
        devices = self.list_devices(org_id, rack_id)
        for device in devices:
            if device.get("id") != device_id:
                continue
            gone = next(
                (c for c in device.get("children", []) if c.get("id") == child_id), None
            )
            device["children"] = [c for c in device.get("children", [])
                                  if c.get("id") != child_id]
            self._write_devices(org_id, rack_id, devices)
            if gone:
                _resync_config(self.store, org_id, gone.get("configuration_id"))
            return
        raise NotFound(f"Device {device_id} not on this rack")

    # ------------------------------------------------------------------
    # links
    # ------------------------------------------------------------------
    def list_links(self, org_id: str, rack_id: str) -> list[dict]:
        data = read_json(self._links_path(org_id, rack_id), {}) or {}
        links = data.get("links", []) if isinstance(data, dict) else []
        out = []
        for link in links:
            link.setdefault("id", new_link_id())
            link.setdefault("kind", "copper")
            kind = LINK_KINDS.get(link["kind"], LINK_KINDS["copper"])
            # The VLAN decides the colour; the media decides how it is drawn.
            link["colour"] = vlan_colour(link.get("vlan_id"), link.get("network_name", ""))
            link["dashed"] = bool(kind["dashed"])
            link["width"] = kind["width"]
            out.append(link)
        return out

    def _write_links(self, org_id: str, rack_id: str, links: list[dict]) -> None:
        write_json(
            self._links_path(org_id, rack_id),
            {"rack_id": rack_id, "links": links, "updated_at": iso()},
        )

    def add_link(self, org_id: str, rack_id: str, data: dict, actor: str = "system") -> dict:
        devices = {d["id"]: d for d in self.list_devices(org_id, rack_id)}
        source = str(data.get("from_device") or "")
        target = str(data.get("to_device") or "")
        if source not in devices:
            raise RackError("Pick the device the cable starts from.")
        if target and target not in devices:
            raise RackError("Pick a device on this rack to connect to.")
        if source and target and source == target:
            raise RackError("A device cannot be cabled to itself.")

        link = {
            "id": data.get("id") or new_link_id(),
            "from_device": source,
            "from_port": str(data.get("from_port") or ""),
            "to_device": target,
            "to_port": str(data.get("to_port") or ""),
            "vlan_id": str(data.get("vlan_id") or ""),
            "network_id": str(data.get("network_id") or ""),
            "network_name": str(data.get("network_name") or ""),
            "kind": data.get("kind") if data.get("kind") in LINK_KINDS else "copper",
            "label": str(data.get("label") or ""),
            "notes": str(data.get("notes") or ""),
            "created_at": iso(),
            "created_by": actor,
        }
        links = self.list_links(org_id, rack_id)
        links.append(link)
        self._write_links(org_id, rack_id, links)
        self.store.log_activity(
            actor, "create", "racklinks", link["id"], org_id,
            f"{devices[source].get('label')} -> "
            f"{devices.get(target, {}).get('label') or 'outside'}",
        )
        _resync_devices(self.store, org_id,
                        [devices.get(source), devices.get(target)])
        # Return it decorated the way every reader expects (colour, width,
        # dashed) so a caller never sees a different shape to list_links().
        return self.list_links(org_id, rack_id)[-1]

    def update_link(self, org_id: str, rack_id: str, link_id: str, patch: dict,
                    actor: str = "system") -> dict:
        links = self.list_links(org_id, rack_id)
        for index, link in enumerate(links):
            if link.get("id") != link_id:
                continue
            for key in ("from_port", "to_port", "vlan_id", "network_id", "network_name",
                        "kind", "label", "notes", "to_device"):
                if key in patch:
                    link[key] = str(patch[key] or "")
            self._write_links(org_id, rack_id, links)
            # Re-tagging a cable changes the VLAN list on both endpoints.
            _resync_devices(self.store, org_id, _link_devices(self, org_id, rack_id, link))
            return self.list_links(org_id, rack_id)[index]
        raise NotFound(f"Link {link_id} not on this rack")

    def remove_link(self, org_id: str, rack_id: str, link_id: str,
                    actor: str = "system") -> None:
        links = self.list_links(org_id, rack_id)
        gone = next((l for l in links if l.get("id") == link_id), None)
        keep = [l for l in links if l.get("id") != link_id]
        if gone is None:
            raise NotFound(f"Link {link_id} not on this rack")
        self._write_links(org_id, rack_id, keep)
        self.store.log_activity(actor, "delete", "racklinks", link_id, org_id, "")
        # The endpoints lose a cable: their counts and VLANs have to follow.
        _resync_devices(self.store, org_id, _link_devices(self, org_id, rack_id, gone))

    # ------------------------------------------------------------------
    # validation helpers
    # ------------------------------------------------------------------
    def _clamp_unit(self, rack: dict, unit: Any, height: int) -> int:
        top = self.rack_height(rack)
        try:
            value = int(unit)
        except (TypeError, ValueError):
            value = 1
        # A 2U device at 42 would need 43; clamp so it never hangs out of the rack.
        highest = max(1, top - height + 1)
        return max(1, min(value, highest))

    def _assert_free(self, devices: list[dict], unit: int, height: int, face: str,
                     ignore: str = "", full_depth: bool = False) -> None:
        """Two devices may share a U only when they are on opposite faces and
        neither spans the full depth.

        ``full_depth`` describes the device *being placed*. Checking only the
        existing devices made the rule asymmetric: a shallow part could sit on
        the back of a full-depth server (correctly refused), but a full-depth
        server could be dropped straight through a back-mounted PDU. Both
        directions have to be refused, and the message has to say which U range
        conflicts so the operator can see the fix.
        """
        wanted = set(range(unit, unit + height))
        for device in devices:
            if device.get("id") == ignore:
                continue
            theirs = set(
                range(
                    int(device.get("unit") or 1),
                    int(device.get("unit") or 1) + int(device.get("height") or 1),
                )
            )
            same_face = device.get("face", "Front") == face

            if same_face:
                clash = wanted & theirs
                if clash:
                    raise RackError(
                        f"U{min(clash)}–U{max(clash)} already occupied by "
                        f"{device.get('label')} on the {face.lower()}."
                    )
                continue

            # Opposite faces: they may overlap, unless either one is full-depth.
            clash = wanted & theirs
            if not clash:
                continue
            if full_depth:
                raise RackError(
                    f"{device.get('label')} is on the "
                    f"{device.get('face', 'Front').lower()} at "
                    f"U{min(clash)}–U{max(clash)}, so this device cannot be "
                    f"full-depth there."
                )
            if device.get("full_depth"):
                raise RackError(
                    f"{device.get('label')} is full-depth, so it blocks "
                    f"U{min(clash)}–U{max(clash)} on both faces."
                )

    # ------------------------------------------------------------------
    # derived views
    # ------------------------------------------------------------------
    def elevation(self, org_id: str, rack_id: str) -> dict:
        """Everything the rack renderer needs, computed once.

        * units counted top-down (the way a rack is drawn), 1U at the bottom
        * per-unit occupancy for both faces
        * links resolved to pixel-friendly endpoint hints
        """
        rack = self.get_rack(org_id, rack_id)
        height = self.rack_height(rack)
        devices = self.list_devices(org_id, rack_id)
        links = self.list_links(org_id, rack_id)

        by_id = {d["id"]: d for d in devices}
        front: dict[int, str] = {}
        back: dict[int, str] = {}
        # A full-depth device occupies the *other* face's slot as well, because
        # nothing else can go there. Tracking that separately lets the renderer
        # draw a solid panel instead of an empty slot that looks placeable.
        blocked_front: dict[int, str] = {}
        blocked_back: dict[int, str] = {}
        for device in devices:
            face = device.get("face", "Front")
            span = range(int(device["unit"]), int(device["unit"]) + int(device["height"]))
            for unit in span:
                (back if face == "Back" else front)[unit] = device["id"]
                if device.get("full_depth"):
                    (blocked_front if face == "Back" else blocked_back)[unit] = device["id"]

        rows = []
        for unit in range(height, 0, -1):
            rows.append(
                {
                    "unit": unit,
                    "front": by_id.get(front.get(unit)),
                    "back": by_id.get(back.get(unit)),
                    # the opposite face is blocked because a full-depth device
                    # spans the whole depth here — draw a panel, not an empty slot
                    "front_blocked": by_id.get(blocked_front.get(unit)),
                    "back_blocked": by_id.get(blocked_back.get(unit)),
                    "front_starts": bool(
                        front.get(unit)
                        and by_id[front[unit]].get("unit") == unit
                    ),
                    "back_starts": bool(
                        back.get(unit)
                        and by_id[back[unit]].get("unit") == unit
                    ),
                }
            )

        # Resolve each link for the renderer. Ports become an index into the
        # device's port list so the SVG can draw from the right socket.
        resolved = []
        for link in links:
            source = by_id.get(link.get("from_device"))
            target = by_id.get(link.get("to_device")) if link.get("to_device") else None
            resolved.append(
                {
                    **link,
                    "from_device_obj": source,
                    "to_device_obj": target,
                    "from_port_index": _port_index(source, link.get("from_port")),
                    "to_port_index": _port_index(target, link.get("to_port")),
                    "from_label": (source or {}).get("label", ""),
                    "to_label": (target or {}).get("label", "outside the rack"),
                }
            )

        return {
            "rack": rack,
            "height": height,
            "devices": devices,
            "links": resolved,
            "rows": rows,
            "used_units": len({u for u in front} | {u for u in back}),
            "vlans": self.vlan_legend(links),
        }

    @staticmethod
    def vlan_legend(links: list[dict]) -> list[dict]:
        seen: dict[str, dict] = {}
        for link in links:
            vlan = str(link.get("vlan_id") or "")
            key = vlan or (link.get("network_name") or "untagged")
            if key in seen:
                seen[key]["count"] += 1
                continue
            seen[key] = {
                "vlan_id": vlan,
                "name": link.get("network_name") or ("Untagged" if not vlan else f"VLAN {vlan}"),
                "colour": vlan_colour(vlan, link.get("network_name", "")),
                "count": 1,
            }
        order = lambda v: (v["vlan_id"] == "", (int(v["vlan_id"]) if v["vlan_id"].isdigit() else 9999), v["name"])
        return sorted(seen.values(), key=order)

    def rack_summary(self, org_id: str, rack: dict) -> dict:
        devices = self.list_devices(org_id, rack["id"])
        height = self.rack_height(rack)
        used = set()
        for device in devices:
            for unit in range(int(device["unit"]), int(device["unit"]) + int(device["height"])):
                used.add(unit)
        return {
            "devices": len(devices),
            "links": len(self.list_links(org_id, rack["id"])),
            "height": height,
            "used_units": len(used),
            "free_units": max(0, height - len(used)),
            "percent": round(len(used) / height * 100, 1) if height else 0.0,
        }

    def org_overview(self, org_id: str) -> dict:
        racks = self.list_racks(org_id)
        rows = []
        totals = {"racks": len(racks), "devices": 0, "links": 0, "units": 0, "used": 0}
        for rack in racks:
            summary = self.rack_summary(org_id, rack)
            totals["devices"] += summary["devices"]
            totals["links"] += summary["links"]
            totals["units"] += summary["height"]
            totals["used"] += summary["used_units"]
            rows.append({**rack, "summary": summary})
        totals["percent"] = (
            round(totals["used"] / totals["units"] * 100, 1) if totals["units"] else 0.0
        )
        return {"racks": rows, "totals": totals}


# ---------------------------------------------------------------------------
# cross-record stamps
# ---------------------------------------------------------------------------
#: A rack edit is the truth; a configuration only carries a copy of the facts
#: a reader needs. These helpers push that copy across, through the one write
#: path in :mod:`app.rack_links`, so no caller has to know which fields to set.
#: Failures are swallowed on purpose: a stale stamp is a smaller problem than an
#: edit that refused to save because a cache could not be refreshed.
def _resync_config(store, org_id: str, config_id: Any) -> None:
    config_id = str(config_id or "")
    if not config_id:
        return
    from . import rack_links

    try:
        rack_links.resync_config(store, org_id, config_id)
    except (NotFound, OSError, ValueError, TypeError):
        return


def _resync_devices(store, org_id: str, devices: list[dict | None] | None) -> None:
    for device in devices or []:
        _resync_config(store, org_id, (device or {}).get("configuration_id"))


def _link_devices(api: "Racks", org_id: str, rack_id: str, link: dict) -> list[dict | None]:
    """The two devices a cable is plugged into, as full device records."""
    by_id = {d["id"]: d for d in api.list_devices(org_id, rack_id)}
    return [by_id.get(link.get("from_device")), by_id.get(link.get("to_device"))]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _port_index(device: dict | None, port_id: Any) -> int:
    if not device or not port_id:
        return -1
    for index, port in enumerate(device.get("ports") or []):
        if port.get("id") == port_id or port.get("name") == port_id:
            return index
    return -1


def _normalise_ports(raw: Any) -> list[dict]:
    """Accept a list of ports, an int (generate N), or a count + a prefix."""
    if not raw:
        return []
    if isinstance(raw, int):
        return [{"id": f"p{i}", "name": f"Port {i}", "kind": "rj45"} for i in range(1, raw + 1)]
    out = []
    for index, port in enumerate(raw, start=1):
        if isinstance(port, str):
            out.append({"id": f"p{index}", "name": port, "kind": "rj45"})
        elif isinstance(port, dict):
            out.append(
                {
                    "id": str(port.get("id") or f"p{index}"),
                    "name": str(port.get("name") or f"Port {index}"),
                    "kind": str(port.get("kind") or "rj45"),
                }
            )
    return out


def ports_for_type(device_type: str, count: int | None = None) -> list[dict]:
    """Sensible default port names per device type.

    A type that has no data ports at all (a cable manager, a blanking panel, a
    UPS) returns an empty list rather than a meaningless set of eight — that is
    what stops ports "lingering" on parts that never had any.
    """
    if device_type not in PORTED_TYPES:
        return []
    if count is None:
        count = 24 if device_type in ("Switch", "Patch panel", "Patchbox") else 8
    prefixes = {
        "Switch": "Gi1/0/{n}",
        "Patch panel": "{n}",
        "Patchbox": "{n}",
        "Router": "Gi0/{n}",
        "Firewall": "Port {n}",
        "Server / controller": "eth{n}",
        "Storage": "eth{n}",
        "NVR": "eth{n}",
    }
    pattern = prefixes.get(device_type, "{n}")
    return [
        {"id": f"p{n}", "name": pattern.format(n=n), "kind": "rj45"}
        for n in range(1, int(count) + 1)
    ]
