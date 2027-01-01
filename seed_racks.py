"""Demo rack layouts for seed.py.

Kept apart from seed.py because a rack fixture is a layout, not a record: it
describes where things sit and how they are cabled, which is a different kind of
fact to "this server exists".

The layouts here are deliberately realistic rather than pretty: a patch panel at
the top, a cable manager between rows, the access switch at U40, servers lower
down with the cables fanning between them, and a PDU on the back face at the
same units as the kit it powers. That is exactly the shape the rack editor needs
to prove itself against.

Every device links back to a real seeded configuration where one exists, so the
demo shows the configuration ↔ rack pivot working.
"""

from __future__ import annotations

#: The demo actor, mirroring seed.ADMIN. Defined here so this module can be
#: imported and exercised on its own without dragging in the whole fixture.
ADMIN = "admin"

#: One entry per organization that gets a rack.
#:
#: ``devices`` are (label, device_type, unit, height, face, configuration name)
#: and ``links`` are (from label, from port, to label, to port, vlan, network,
#: kind, cable label). Ports are 1-based indices into the generated port list.
RACKS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "NW-RK01 Main rack",
            "location": "HQ — Server room",
            "u_height": 42,
            "description": "Primary server rack. Core switching, virtualisation and storage.",
            "devices": [
                ("PP-01", "Patch panel", 42, 1, "Front", None),
                ("CM-01", "Cable manager", 41, 1, "Front", None),
                ("SW-CORE-01", "Switch", 40, 1, "Front", None),
                ("SW-ACC-01", "Switch", 39, 1, "Front", None),
                ("CM-02", "Cable manager", 38, 1, "Front", None),
                ("PDU-A", "PDU", 40, 1, "Back", None),
                ("UPS-01", "UPS / power backup", 2, 3, "Front", None),
                ("DC01", "Server / controller", 24, 1, "Front", "NW-DC01"),
                ("DC02", "Server / controller", 23, 1, "Front", "NW-DC02"),
                ("FS01", "Storage", 20, 2, "Front", "NW-FS01"),
                ("FW01", "Firewall", 33, 1, "Front", "NW-EDGE-FW01"),
                ("SHELF-01", "Shelf / blank", 16, 1, "Front", None),
            ],
            "links": [
                ("PP-01", 1, "SW-ACC-01", 1, "10", "Northwind Core LAN", "copper", "Patch 1"),
                ("PP-01", 2, "SW-ACC-01", 2, "10", "Northwind Core LAN", "copper", "Patch 2"),
                ("PP-01", 3, "SW-ACC-01", 3, "20", "Northwind Voice VLAN", "copper", "Patch 3"),
                ("PP-01", 4, "SW-ACC-01", 4, "30", "Northwind Guest Wi-Fi", "copper", None),
                ("SW-ACC-01", 23, "SW-CORE-01", 1, "10", "Northwind Core LAN", "dac", "Uplink A"),
                ("SW-ACC-01", 24, "SW-CORE-01", 2, "10", "Northwind Core LAN", "dac", "Uplink B"),
                ("SW-CORE-01", 5, "DC01", 1, "10", "Northwind Core LAN", "copper", "DC01 eth0"),
                ("SW-CORE-01", 6, "DC02", 1, "10", "Northwind Core LAN", "copper", "DC02 eth0"),
                ("SW-CORE-01", 7, "FS01", 1, "10", "Northwind Core LAN", "fibre", "Storage A"),
                ("SW-CORE-01", 8, "FS01", 2, "10", "Northwind Core LAN", "fibre", "Storage B"),
                ("SW-CORE-01", 9, "FW01", 1, "99", "Northwind Edge / WAN", "copper", "Edge transit"),
            ],
            "children": [
                # Guests carry an IP so the card can show it, but no
                # configuration_id: each of these has no asset record of its own
                # in this fixture. Pointing one at its *host's* configuration
                # would make the same record both the device and its guest.
                ("FS01", [
                    ("dc01", "vm", "10.10.1.10", None),
                    ("fs01-nfs", "service", "10.10.1.20", None),
                    ("backup-agent", "container", "", None),
                ]),
                ("DC01", [
                    ("print01", "vm", "10.10.1.31", None),
                    ("hvsrv01", "vm", "", None),
                ]),
            ],
        }
    ],
    "contoso-ltd": [
        {
            "name": "CT-RK01 Core rack",
            "location": "HQ — Comms room",
            "u_height": 24,
            "description": "Half-height core rack for the Contoso office.",
            "devices": [
                ("PP-01", "Patch panel", 24, 1, "Front", None),
                ("SW-01", "Switch", 23, 1, "Front", None),
                ("FW-01", "Firewall", 22, 1, "Front", "CT-FW01"),
                ("RT-01", "Router", 21, 1, "Front", None),
                ("PDU-A", "PDU", 23, 1, "Back", None),
                ("SQL01", "Server / controller", 14, 2, "Front", "CT-SQL01"),
                ("UPS-01", "UPS / power backup", 1, 2, "Front", None),
            ],
            "links": [
                ("PP-01", 1, "SW-01", 1, "1", "Contoso Office VLAN 1", "copper", None),
                ("PP-01", 2, "SW-01", 2, "30", "Contoso CAD VLAN 30", "copper", None),
                ("SW-01", 22, "FW-01", 1, "1", "Contoso Office VLAN 1", "copper", "To edge"),
                ("FW-01", 2, "RT-01", 1, "999", "Contoso ISP / WAN", "copper", "WAN"),
                ("SW-01", 5, "SQL01", 1, "40", "Contoso Server VLAN 40", "fibre", "SQL01"),
            ],
            "children": [
                ("SQL01", [
                    ("sql01", "vm", "10.20.5.60", "CT-SQL01"),
                    ("reporting", "service", "", None),
                ]),
            ],
        }
    ],
    "fabrikam-health": [
        {
            "name": "FH-RK01 Clinical rack",
            "location": "Clinic — Locked cabinet",
            "u_height": 18,
            "description": "Clinical VLAN cabinet. Restricted access, PHI systems only.",
            "devices": [
                ("PP-01", "Patch panel", 18, 1, "Front", None),
                ("SW-01", "Switch", 17, 1, "Front", None),
                ("FW-01", "Firewall", 16, 1, "Front", None),
                ("FH-DC01", "Server / controller", 10, 1, "Front", "FH-DC01"),
                ("FH-NAS-BACKUP", "Storage", 8, 2, "Front", "FH-NAS-BACKUP"),
                ("PDU-A", "PDU", 17, 1, "Back", None),
            ],
            "links": [
                ("PP-01", 1, "SW-01", 1, "30", "Fabrikam Clinical VLAN 30", "copper", "Nurse station"),
                ("PP-01", 2, "SW-01", 2, "30", "Fabrikam Clinical VLAN 30", "copper", "WOW cart"),
                ("SW-01", 10, "FH-DC01", 1, "30", "Fabrikam Clinical VLAN 30", "copper", None),
                ("SW-01", 11, "FH-NAS-BACKUP", 1, "30", "Fabrikam Clinical VLAN 30", "copper", None),
                ("SW-01", 12, "FW-01", 1, "99", "Fabrikam Uplink", "copper", None),
            ],
            "children": [],
        }
    ],
}


def ports_for(label: str, device_type: str) -> list[dict]:
    """Port names that suit the device, so the elevation reads plausibly."""
    if device_type in ("Switch",):
        return [{"id": f"p{n}", "name": f"Gi1/0/{n}", "kind": "rj45"} for n in range(1, 25)]
    if device_type in ("Patch panel", "Patchbox"):
        return [{"id": f"p{n}", "name": str(n), "kind": "rj45"} for n in range(1, 25)]
    if device_type == "Firewall":
        return [{"id": f"p{n}", "name": f"Port {n}", "kind": "rj45"} for n in range(1, 9)]
    if device_type == "Router":
        return [{"id": f"p{n}", "name": f"Gi0/{n}", "kind": "rj45"} for n in range(1, 5)]
    if device_type in ("Server / controller", "Storage", "NVR"):
        return [{"id": f"p{n}", "name": f"eth{n}", "kind": "rj45"} for n in range(1, 5)]
    if device_type in ("PDU",):
        return [{"id": f"p{n}", "name": f"C13-{n}", "kind": "power"} for n in range(1, 9)]
    return []


def seed_racks(store, counts: dict[str, dict[str, int]]) -> None:
    """Write the demo racks. Safe to re-run: existing racks are skipped."""
    from app.racks import Racks

    racks = Racks(store)
    for org_id, specs in RACKS.items():
        for spec in specs:
            if any(r.get("name") == spec["name"] for r in racks.list_racks(org_id)):
                continue
            rack = store.create_record(org_id, "racks", {
                "name": spec["name"],
                "location": spec["location"],
                "u_height": spec["u_height"],
                "rack_width": "19″",
                "power_circuits": "A: 16A · B: 16A",
                "status": "Active",
                "description": spec["description"],
                "notes": "",
                "tags": ["rack", "physical"],
            }, ADMIN)

            # configurations by name, so links can point at the real records
            by_name = {c.get("name"): c for c in store.list_records(org_id, "configurations")}

            placed: dict[str, str] = {}
            for label, dtype, unit, height, face, config_name in spec["devices"]:
                config = by_name.get(config_name) if config_name else None
                device = racks.add_device(org_id, rack["id"], {
                    "label": label,
                    "device_type": dtype,
                    "unit": unit,
                    "height": height,
                    "face": face,
                    "configuration_id": config["id"] if config else "",
                    "ports": ports_for(label, dtype),
                }, actor=ADMIN)
                placed[label] = device["id"]
                # stamp the reverse pointer so the configuration knows its rack
                if config:
                    store.update_record(org_id, "configurations", config["id"], {
                        "rack_id": rack["id"],
                        "rack_unit": unit,
                        "rack_face": face,
                        "rack_height": height,
                    }, ADMIN)

            for from_label, port, to_label, to_port, vlan, network, kind, label in spec["links"]:
                if from_label not in placed or to_label not in placed:
                    continue
                racks.add_link(org_id, rack["id"], {
                    "from_device": placed[from_label],
                    "from_port": f"p{port}",
                    "to_device": placed[to_label],
                    "to_port": f"p{to_port}",
                    "vlan_id": vlan,
                    "network_name": network,
                    "kind": kind,
                    "label": label or "",
                }, actor=ADMIN)

            for host_label, children in spec.get("children", []):
                if host_label not in placed:
                    continue
                for label, kind, ip, config_name in children:
                    child_config = by_name.get(config_name) if config_name else None
                    racks.add_child(org_id, rack["id"], placed[host_label], {
                        "label": label,
                        "kind": kind,
                        "ip": ip,
                        "configuration_id": child_config["id"] if child_config else "",
                    }, actor=ADMIN)

            counts.setdefault(spec["name"], {})["racks"] = 1
