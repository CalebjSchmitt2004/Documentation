#!/usr/bin/env python3
"""Seed a realistic MSP-style demo vault.

Usage
-----
    python seed.py [--reset] [--data DIR]

    --reset      delete everything inside DIR first (the directory itself is kept)
    --data DIR   where to write the vault (default: ./data next to this script)

It only uses the standard library plus the ``app`` package, and it talks to the
vault exclusively through :class:`app.storage.Store`, so every record is a plain
JSON file, every document body is a real ``.md`` file, and every attachment is
stored byte-for-byte.

The dataset is deterministic: the same script always produces the same names,
ids and relationships (timestamps move with the clock, everything else is
fixed), which makes it safe to re-run with ``--reset`` for demos and tests.

Run it from the project root so ``app`` is importable, e.g.::

    PYTHONPATH=. .venv/bin/python seed.py --reset
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import random
import shutil
import struct
import sys
import zlib
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:  # allow `python seed.py` without PYTHONPATH
    sys.path.insert(0, str(ROOT))

from app.storage import (
    ORG_COLLECTIONS,
    Store,
    read_json,
    write_json,
)
from app.utils import iso, slugify, utcnow

ADMIN = "admin"
DEFAULT_DATA_DIR = ROOT / "data"
RNG = random.Random(20260419)

# ---------------------------------------------------------------------------
# helpers: deterministic ids, links and staggered timestamps
# ---------------------------------------------------------------------------
PREFIX = {
    "configurations": "cfg",
    "contacts": "con",
    "locations": "loc",
    "passwords": "pwd",
    "domains": "dom",
    "ssl_certificates": "ssl",
    "flexible_assets": "fa",
    "documents": "doc",
    "attachments": "att",
    "networks": "net",
    "vendors": "ven",
    "websites": "web",
    "checklists": "chk",
}


def rid(collection: str, name: str) -> str:
    """Readable, stable record id: ('configurations', 'NW-DC01') -> cfg_nw_dc01."""
    return f"{PREFIX[collection]}_{slugify(name, 'record').replace('-', '_')}"


def rel(collection: str, *names: str) -> list[str]:
    """Cross-reference list, e.g. rel('configurations', 'NW-DC01')."""
    return [f"{collection}:{rid(collection, name)}" for name in names]


def days_from_now(days: float) -> str:
    """Date (YYYY-MM-DD) offset from today - negative means in the past."""
    return (utcnow().date() + timedelta(days=int(days))).isoformat()


def _stamp(created_days: float, updated_days: float) -> tuple[str, str]:
    now = utcnow()
    created = now - timedelta(
        days=created_days, hours=RNG.uniform(0, 7), minutes=RNG.uniform(0, 59)
    )
    updated = now - timedelta(
        days=updated_days, hours=RNG.uniform(0, 9), minutes=RNG.uniform(0, 59)
    )
    if updated <= created:  # always later than creation, never in the future
        updated = created + timedelta(hours=RNG.uniform(2, 30))
    if updated > now:
        updated = now - timedelta(minutes=RNG.uniform(5, 120))
    return iso(created), iso(updated)


# Collected (org, collection, id) -> (created_at, updated_at); applied in one
# final pass so records touched by update_record() keep their demo timestamps.
STAMPS: dict[tuple[str, str, str], tuple[str, str]] = {}


def create(store: Store, org_id: str, collection: str, data: dict) -> dict:
    """Create a record with staggered timestamps and admin authorship."""
    data = dict(data)
    created_days = data.pop("_created_days", None)
    updated_days = data.pop("_updated_days", None)
    if created_days is None:
        created_days = RNG.uniform(40, 350)
    if updated_days is None:
        # Two thirds of the estate was touched recently; the rest keeps older edits
        # so "last updated" columns and the activity feed look lived-in.
        if RNG.random() < 0.66:
            updated_days = RNG.uniform(0.2, 75)
        else:
            updated_days = RNG.uniform(0.2, float(created_days))
    created_days = max(1.0, float(created_days))
    updated_days = min(max(0.05, float(updated_days)), created_days - 0.2)
    # A stable third of the older records keeps its last edit months ago, so the
    # "Updated" column and the activity feed span the whole year instead of all
    # clustering in the last few weeks.
    stable = zlib.crc32(str(data.get("id") or data.get("name")).encode())
    if updated_days < 95 and created_days > 150 and stable % 3 == 0:
        updated_days = RNG.uniform(100, min(340.0, created_days - 0.5))
    created_at, updated_at = _stamp(created_days, updated_days)

    payload = {
        "created_at": created_at,
        "updated_at": updated_at,
        "created_by": ADMIN,
        "updated_by": ADMIN,
        "tags": [],
        **data,
    }
    payload["tags"] = list(payload.get("tags") or [])
    record = store.create_record(org_id, collection, payload, actor=ADMIN)
    STAMPS[(org_id, collection, record["id"])] = (created_at, updated_at)
    return record


def apply_timestamps(store: Store) -> None:
    """Force every record back to its staggered created_at/updated_at."""
    for (org_id, collection, rec_id), (created_at, updated_at) in STAMPS.items():
        path = store.record_path(org_id, collection, rec_id)
        record = read_json(path)
        if not isinstance(record, dict):
            continue
        record["created_at"] = created_at
        record["updated_at"] = updated_at
        record["created_by"] = ADMIN
        record["updated_by"] = ADMIN
        record.setdefault("tags", [])
        write_json(path, record)


# ---------------------------------------------------------------------------
# stdlib PNG writer (a small, valid network diagram for the attachments demo)
# ---------------------------------------------------------------------------
def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def network_diagram_png(width: int = 560, height: int = 320) -> bytes:
    """Draw a blocky 'network diagram' and encode it as a valid 8-bit RGB PNG."""
    bg = (247, 249, 252)
    ink = (30, 41, 59)
    img = [[list(bg) for _ in range(width)] for _ in range(height)]

    def rect(x0, y0, x1, y1, fill, outline=ink):
        x0, x1 = max(0, min(x0, x1)), min(width, max(x0, x1))
        y0, y1 = max(0, min(y0, y1)), min(height, max(y0, y1))
        for y in range(y0, y1):
            row = img[y]
            for x in range(x0, x1):
                row[x] = list(fill)
        for x in range(x0, x1):
            img[y0][x] = list(outline)
            img[y1 - 1][x] = list(outline)
        for y in range(y0, y1):
            img[y][x0] = list(outline)
            img[y][x1 - 1] = list(outline)

    def line(x0, y0, x1, y1, color=(100, 116, 139), thick=3):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = round(x0 + (x1 - x0) * i / steps)
            y = round(y0 + (y1 - y0) * i / steps)
            for dy in range(-thick // 2, thick // 2 + 1):
                for dx in range(-thick // 2, thick // 2 + 1):
                    if 0 <= y + dy < height and 0 <= x + dx < width:
                        img[y + dy][x + dx] = list(color)

    # WAN cloud -> firewall -> core switch -> server / NAS / access point
    rect(24, 24, 144, 84, (219, 234, 254))
    line(84, 84, 84, 122)
    rect(44, 122, 124, 176, (254, 226, 226))
    line(84, 176, 84, 206)
    line(84, 206, 280, 206)
    rect(230, 186, 330, 228, (220, 252, 231))
    line(255, 228, 255, 262)
    line(305, 228, 305, 262)
    rect(196, 262, 314, 300, (226, 232, 240))
    rect(352, 262, 470, 300, (254, 249, 195))
    line(330, 207, 470, 207)
    line(470, 207, 470, 262)
    rect(474, 150, 536, 190, (243, 232, 255))
    line(470, 207, 505, 207)
    line(505, 207, 505, 190)

    raw = bytearray()
    for row in img:
        raw.append(0)  # filter type 0 (None)
        for pixel in row:
            raw.extend(pixel)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + _png_chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------
# organizations
# ---------------------------------------------------------------------------
ORGS: list[dict] = [
    {
        "id": "northwind-traders",
        "name": "Northwind Traders",
        "description": (
            "Regional wholesale distributor of outdoor and marine equipment. "
            "Two warehouses, 48 staff, Microsoft 365 Business Premium, "
            "co-managed under a 24x7 monitoring retainer."
        ),
        "url": "https://www.northwindtraders.com",
        "phone_number": "+1 360 555 0142",
        "address_1": "4820 Marine Drive",
        "address_2": "Suite 200",
        "city": "Bellingham",
        "region": "WA",
        "postal_code": "98225",
        "country": "United States",
        "tags": ["wholesale", "co-managed", "retainer", "priority"],
        "_created_days": 352,
        "_updated_days": 6,
    },
    {
        "id": "contoso-ltd",
        "name": "Contoso Ltd",
        "description": (
            "Precision components manufacturer in Greater Manchester. 120 staff "
            "across two shifts, on-prem SQL ERP, Sophos estate, "
            "quarterly security reviews."
        ),
        "url": "https://www.contoso.co.uk",
        "phone_number": "+44 161 555 0188",
        "address_1": "Unit 7, Kingsway Business Park",
        "address_2": "Brooks Drive",
        "city": "Manchester",
        "region": "Greater Manchester",
        "postal_code": "M23 9GB",
        "country": "United Kingdom",
        "tags": ["manufacturing", "co-managed", "uk", "erp"],
        "_created_days": 288,
        "_updated_days": 19,
    },
    {
        "id": "fabrikam-health",
        "name": "Fabrikam Health",
        "description": (
            "Multi-site private healthcare group: 3 clinics and a central records "
            "platform. HIPAA-aligned backups, MFA everywhere, 1 hour RTO for "
            "clinical systems."
        ),
        "url": "https://www.fabrikamhealth.com",
        "phone_number": "+1 919 555 0117",
        "address_1": "2350 Health Park Boulevard",
        "address_2": "Suite 400",
        "city": "Raleigh",
        "region": "NC",
        "postal_code": "27607",
        "country": "United States",
        "tags": ["healthcare", "hipaa", "priority", "managed"],
        "_created_days": 203,
        "_updated_days": 3,
    },
]

# ---------------------------------------------------------------------------
# locations
# ---------------------------------------------------------------------------
LOCATIONS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Northwind HQ & Main Warehouse",
            "address_1": "4820 Marine Drive",
            "address_2": "Suite 200",
            "city": "Bellingham",
            "region": "WA",
            "postal_code": "98225",
            "country": "United States",
            "time_zone": "America/Los_Angeles",
            "phone_number": "+1 360 555 0142",
            "description": (
                "Head office, sales floor, server room and main picking warehouse. "
                "Server room is on the 2nd floor, badge access via facilities."
            ),
            "notes": "Loading bay closes at 16:30 — schedule on-site work before 15:00.",
            "tags": ["head-office", "warehouse", "datacentre"],
            "_created_days": 350,
            "_updated_days": 120,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Contoso Manchester Works",
            "address_1": "Unit 7, Kingsway Business Park",
            "address_2": "Brooks Drive",
            "city": "Manchester",
            "region": "Greater Manchester",
            "postal_code": "M23 9GB",
            "country": "United Kingdom",
            "time_zone": "Europe/London",
            "phone_number": "+44 161 555 0188",
            "description": (
                "Main factory and office. Comms cabinet in the production office, "
                "fibre terminates in the ground-floor riser."
            ),
            "notes": "Site contact for access: Chloe Fitzgerald (Finance) out of hours.",
            "tags": ["factory", "office", "uk"],
            "_created_days": 287,
            "_updated_days": 64,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Fabrikam Health — Raleigh Clinic",
            "address_1": "2350 Health Park Boulevard",
            "address_2": "Suite 400",
            "city": "Raleigh",
            "region": "NC",
            "postal_code": "27607",
            "country": "United States",
            "time_zone": "America/New_York",
            "phone_number": "+1 919 555 0117",
            "description": (
                "Flagship clinic plus the records server room. Clinic hours "
                "07:00–19:00, so change windows start at 20:00 ET."
            ),
            "notes": "Patient areas require escorted access. Never carry equipment through "
            "the waiting room during clinic hours.",
            "tags": ["clinic", "hipaa", "server-room"],
            "_created_days": 202,
            "_updated_days": 41,
        },
    ],
}

# ---------------------------------------------------------------------------
# contacts
# ---------------------------------------------------------------------------
CONTACTS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Dana Whitmore",
            "title": "IT Manager",
            "department": "IT",
            "email": "dana.whitmore@northwindtraders.com",
            "phone": "+1 360 555 0142 ext. 101",
            "mobile": "+1 360 555 0177",
            "location_id": rid("locations", "Northwind HQ & Main Warehouse"),
            "is_primary": True,
            "description": "Primary technical contact and approver for out-of-scope work.",
            "notes": "Prefers email. On leave 2026-01-05 to 2026-01-16.",
            "tags": ["primary", "approver", "it"],
            "_created_days": 349,
            "_updated_days": 12,
        },
        {
            "name": "Marcus Bell",
            "title": "Operations Director",
            "department": "Operations",
            "email": "marcus.bell@northwindtraders.com",
            "phone": "+1 360 555 0142 ext. 118",
            "mobile": "+1 360 555 0190",
            "location_id": rid("locations", "Northwind HQ & Main Warehouse"),
            "is_primary": False,
            "description": "Business owner for warehouse systems and the WMS rollout.",
            "notes": "Escalation contact for anything that stops outbound despatch.",
            "tags": ["business-owner", "operations"],
            "_created_days": 300,
            "_updated_days": 88,
        },
        {
            "name": "Priya Raman",
            "title": "Accounts Payable",
            "department": "Finance",
            "email": "priya.raman@northwindtraders.com",
            "phone": "+1 360 555 0142 ext. 125",
            "mobile": "",
            "location_id": rid("locations", "Northwind HQ & Main Warehouse"),
            "is_primary": False,
            "description": "Receives invoices and licence renewals.",
            "notes": "PO required for anything above $1,000.",
            "tags": ["billing", "finance"],
            "_created_days": 260,
            "_updated_days": 30,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Oliver Grant",
            "title": "Managing Director",
            "department": "Executive",
            "email": "oliver.grant@contoso.co.uk",
            "phone": "+44 161 555 0188",
            "mobile": "+44 7700 900112",
            "location_id": rid("locations", "Contoso Manchester Works"),
            "is_primary": True,
            "description": "Account sponsor and final escalation point.",
            "notes": "Weekly summary every Monday 08:30.",
            "tags": ["sponsor", "executive"],
            "_created_days": 285,
            "_updated_days": 22,
        },
        {
            "name": "Aisha Khan",
            "title": "Systems Administrator",
            "department": "IT",
            "email": "aisha.khan@contoso.co.uk",
            "phone": "+44 161 555 0145",
            "mobile": "+44 7700 900148",
            "location_id": rid("locations", "Contoso Manchester Works"),
            "is_primary": False,
            "description": "Day-to-day technical contact, holds domain admin credentials.",
            "notes": "MFA enrolled on the Sophos firewall and the M365 tenant.",
            "tags": ["technical", "it", "mfa"],
            "_created_days": 280,
            "_updated_days": 9,
        },
        {
            "name": "Chloe Fitzgerald",
            "title": "Finance Manager",
            "department": "Finance",
            "email": "chloe.fitzgerald@contoso.co.uk",
            "phone": "+44 161 555 0161",
            "mobile": "+44 7700 900155",
            "location_id": rid("locations", "Contoso Manchester Works"),
            "is_primary": False,
            "description": "ERP system owner for finance modules and approvals.",
            "notes": "Signs off changes that touch the month-end ERP close.",
            "tags": ["finance", "erp"],
            "_created_days": 240,
            "_updated_days": 70,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Renee Duval",
            "title": "Practice Manager",
            "department": "Operations",
            "email": "renee.duval@fabrikamhealth.com",
            "phone": "+1 919 555 0117 ext. 300",
            "mobile": "+1 919 555 0133",
            "location_id": rid("locations", "Fabrikam Health — Raleigh Clinic"),
            "is_primary": True,
            "description": "Primary clinical operations contact and change approver.",
            "notes": "Never schedule changes during clinic hours (07:00–19:00 ET).",
            "tags": ["primary", "approver", "clinical"],
            "_created_days": 200,
            "_updated_days": 4,
        },
        {
            "name": "Tomás Herrera",
            "title": "Compliance Officer",
            "department": "Compliance",
            "email": "tomas.herrera@fabrikamhealth.com",
            "phone": "+1 919 555 0117 ext. 322",
            "mobile": "+1 919 555 0141",
            "location_id": rid("locations", "Fabrikam Health — Raleigh Clinic"),
            "is_primary": False,
            "description": "HIPAA privacy/security officer, approves access and audit requests.",
            "notes": "Requires written evidence for every access change to PHI systems.",
            "tags": ["hipaa", "compliance", "security"],
            "_created_days": 150,
            "_updated_days": 27,
        },
    ],
}

# ---------------------------------------------------------------------------
# configurations
# ---------------------------------------------------------------------------
CONFIGURATIONS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "NW-DC01",
            "configuration_type": "Server",
            "status": "Active",
            "model": "Dell PowerEdge R650",
            "serial_number": "7T2K9M3",
            "primary_ip": "10.10.1.10",
            "hostname": "NW-DC01",
            "operating_system": "Windows Server 2022 Standard",
            "cpu": "2 × Intel Xeon Silver 4310 (12c/24t)",
            "ram": "64 GB DDR4 ECC",
            "storage": "2 × 960 GB SSD (RAID 1) + 4 × 2 TB SATA (RAID 10)",
            "purchased_at": days_from_now(-1310),
            "warranty_expires_at": days_from_now(-22),
            "rmm_link": "https://rmm.example-msp.com/agents/cfg_nw_dc01",
            "psa_link": "https://psa.example-msp.com/assets/cfg_nw_dc01",
            "description": "Primary domain controller, DNS, DHCP and file services for the Bellingham site.",
            "notes": (
                "### Roles\n\n- AD DS + DNS + DHCP\n- File server (`\\\\NW-DC01\\Shares`)\n"
                "- Print server\n\n### Known issues\n\nThe RAID controller battery was replaced "
                "under warranty in March; monitor the battery learn cycle."
            ),
            "tags": ["server", "domain-controller", "critical", "warranty-expired"],
            "related_ids": rel(
                "passwords", "NW-DC01 Local Administrator", "Northwind Domain Administrator"
            )
            + rel("networks", "Northwind HQ LAN"),
            "_created_days": 340,
            "_updated_days": 18,
        },
        {
            "name": "NW-DC02",
            "configuration_type": "Server",
            "status": "Active",
            "model": "Dell PowerEdge R550",
            "serial_number": "B7XQ4R2",
            "primary_ip": "10.10.1.11",
            "hostname": "NW-DC02",
            "operating_system": "Windows Server 2019 Standard",
            "cpu": "Intel Xeon Silver 4309Y (8c/16t)",
            "ram": "32 GB DDR4 ECC",
            "storage": "2 × 480 GB SSD (RAID 1) + 2 × 4 TB SATA (RAID 1)",
            "purchased_at": days_from_now(-1100),
            "warranty_expires_at": days_from_now(14),
            "description": "Secondary DC and Veeam backup repository for Northwind.",
            "notes": (
                "Backup chain runs nightly at 23:00; the repository volume is 71% full. "
                "Warranty renewal quote requested from Dell — decision needed this month."
            ),
            "tags": ["server", "domain-controller", "backup-target", "warranty-soon"],
            "related_ids": rel("passwords", "NW-DC01 Local Administrator")
            + rel("configurations", "NW-FS01"),
            "_created_days": 330,
            "_updated_days": 5,
        },
        {
            "name": "NW-EDGE-FW01",
            "configuration_type": "Firewall",
            "status": "Active",
            "model": "Fortinet FortiGate 100F",
            "serial_number": "FG100F-3G4H9A",
            "primary_ip": "10.10.1.1",
            "hostname": "NW-EDGE-FW01",
            "firmware": "FortiOS 7.4.4 build 2662",
            "purchased_at": days_from_now(-870),
            "warranty_expires_at": days_from_now(190),
            "description": "Edge firewall, IPsec VPN terminator and DHCP relay for Northwind.",
            "notes": (
                "FortiGuard UTM bundle renews with the warranty. Two IPsec tunnels: one to the "
                "MSP core, one to the Bellingham secondary warehouse. Change log in "
                "*Firewall Rules Summary*."
            ),
            "tags": ["firewall", "edge", "vpn", "utm"],
            "related_ids": rel("passwords", "FortiGate Edge Admin")
            + rel("documents", "Firewall Rules Summary", "Network Overview"),
            "_created_days": 320,
            "_updated_days": 2,
        },
        {
            "name": "NW-FS01",
            "configuration_type": "NAS",
            "status": "Active",
            "model": "Synology RackStation RS1221+",
            "serial_number": "21B0NS4471",
            "primary_ip": "10.10.1.20",
            "hostname": "NW-FS01",
            "capacity_tb": 24,
            "operating_system": "Synology DSM 7.2.1",
            "purchased_at": days_from_now(-700),
            "warranty_expires_at": days_from_now(45),
            "description": "On-prem file shares and nightly backup target for the warehouse WMS.",
            "notes": "8 × 4 TB in SHR-2. Volume health 94%, drives 3 and 6 have logged reallocations.",
            "tags": ["nas", "storage", "backup-target", "warranty-soon"],
            "related_ids": rel("documents", "Backup & Restore Procedure")
            + rel("configurations", "NW-DC02"),
            "_created_days": 300,
            "_updated_days": 33,
        },
        {
            "name": "NW-WS-RECEPTION",
            "configuration_type": "Workstation",
            "status": "Active",
            "model": "HP EliteDesk 800 G9",
            "serial_number": "CZC3124K7J",
            "primary_ip": "10.10.1.120",
            "hostname": "NW-WS-RECEPTION",
            "operating_system": "Windows 11 Pro 23H2",
            "assigned_to": "Reception Desk",
            "purchased_at": days_from_now(-1240),
            "warranty_expires_at": days_from_now(-60),
            "description": "Front-desk workstation: visitor sign-in, label printer, phones console.",
            "notes": "Out of warranty. Replacement approved in the FY26 hardware plan.",
            "tags": ["workstation", "reception", "warranty-expired", "replace"],
            "related_ids": rel("passwords", "NW-DC01 Local Administrator")
            + rel("contacts", "Dana Whitmore"),
            "_created_days": 290,
            "_updated_days": 55,
        },
        {
            "name": "Microsoft 365 — Northwind Tenant",
            "configuration_type": "Cloud Service",
            "status": "Active",
            "url": "https://admin.microsoft.com",
            "account_owner": "dana.whitmore@northwindtraders.com",
            "plan": "Microsoft 365 Business Premium — 48 seats",
            "renewal_date": days_from_now(9),
            "description": "Tenant-wide M365 subscription, Exchange Online, Teams and Intune.",
            "notes": (
                "Renewal on the 1st. Two seats are unassigned and can be reclaimed. "
                "Global admin is break-glass only; daily work uses CA-bound accounts."
            ),
            "tags": ["cloud", "microsoft-365", "licence", "expiring-soon"],
            "related_ids": rel("passwords", "Northwind Domain Administrator")
            + rel("flexible_assets", "Northwind — Microsoft 365 Business Premium"),
            "_created_days": 260,
            "_updated_days": 1,
        },
        {
            "name": "QuickBooks Desktop Enterprise 24",
            "configuration_type": "Application",
            "status": "Active",
            "vendor": "Intuit",
            "version": "24.0 R4",
            "licence_key": "QBDE-8842-1190-4471",
            "licence_expires_at": days_from_now(330),
            "description": "Finance application hosted on NW-DC01 with a 5-user licence.",
            "notes": "Company file lives on the server share; workstations use the database server manager.",
            "tags": ["application", "finance", "licence"],
            "related_ids": rel("configurations", "NW-DC01") + rel("contacts", "Priya Raman"),
            "_created_days": 230,
            "_updated_days": 77,
        },
    ],
    "contoso-ltd": [
        {
            "name": "CT-SQL01",
            "configuration_type": "Server",
            "status": "Active",
            "model": "HPE ProLiant DL380 Gen10",
            "serial_number": "CZJ9401KLM",
            "primary_ip": "10.20.5.10",
            "hostname": "CT-SQL01",
            "operating_system": "Windows Server 2019 Standard",
            "cpu": "2 × Intel Xeon Gold 5218 (16c/32t)",
            "ram": "128 GB DDR4",
            "storage": "4 × 1.92 TB SSD (RAID 10)",
            "purchased_at": days_from_now(-1600),
            "warranty_expires_at": days_from_now(-40),
            "description": "SQL Server 2019 host for the ERP database (Contoso Manufacturing Suite).",
            "notes": (
                "Out of HPE support since last month — Care Pack quote with Aisha. "
                "Nightly full backup to CT-VEEAM at 01:00, log backups every 15 minutes."
            ),
            "tags": ["server", "sql", "erp", "critical", "warranty-expired"],
            "related_ids": rel("passwords", "Contoso Domain Admin (Azure AD)")
            + rel("documents", "Disaster Recovery Plan"),
            "_created_days": 330,
            "_updated_days": 16,
        },
        {
            "name": "CT-FW01",
            "configuration_type": "Firewall",
            "status": "Active",
            "model": "Sophos XGS 2100",
            "serial_number": "XG21A1M7P90412",
            "primary_ip": "10.20.5.1",
            "hostname": "CT-FW01",
            "firmware": "SFOS 20.0.2 MR-2",
            "purchased_at": days_from_now(-520),
            "warranty_expires_at": days_from_now(300),
            "description": "Edge firewall with two WAN links (fibre primary, FTTC failover) and RED VPN to the MSP.",
            "notes": "Failover tested in November — tunnel re-established in 42 seconds.",
            "tags": ["firewall", "edge", "sd-wan", "sophos"],
            "related_ids": rel("passwords", "Sophos XGS Admin")
            + rel("networks", "Contoso Works LAN"),
            "_created_days": 270,
            "_updated_days": 21,
        },
        {
            "name": "CT-CAD-WS07",
            "configuration_type": "Workstation",
            "status": "Active",
            "model": "Dell Precision 3660 Tower",
            "serial_number": "9J4LT63",
            "primary_ip": "10.20.6.57",
            "hostname": "CT-CAD-WS07",
            "operating_system": "Windows 11 Pro 24H2",
            "assigned_to": "Maya Patel (Design)",
            "cpu": "Intel Core i9-13900K",
            "ram": "64 GB DDR5",
            "storage": "2 TB NVMe + 4 TB SATA",
            "purchased_at": days_from_now(-420),
            "warranty_expires_at": days_from_now(120),
            "description": "CAD workstation for the design office (SolidWorks 2025).",
            "notes": "NVIDIA RTX A4000. BitLocker enabled, recovery key escrowed in the vault.",
            "tags": ["workstation", "cad", "design"],
            "related_ids": rel("passwords", "Contoso Domain Admin (Azure AD)")
            + rel("networks", "Contoso Works LAN"),
            "_created_days": 210,
            "_updated_days": 63,
        },
        {
            "name": "Veeam Backup & Replication",
            "configuration_type": "Application",
            "status": "Active",
            "vendor": "Veeam Software",
            "version": "12.2.0.334",
            "licence_key": "VEEAM-ENTP-4471-9022",
            "licence_expires_at": days_from_now(16),
            "description": "Backup application protecting the ERP SQL host and the file server.",
            "notes": "Licence renewal quote pending with finance. 6 VUL sockets in use.",
            "tags": ["application", "backup", "licence", "expiring-soon"],
            "related_ids": rel("configurations", "CT-SQL01", "CT-FW01")
            + rel("documents", "Disaster Recovery Plan"),
            "_created_days": 200,
            "_updated_days": 8,
        },
    ],
    "fabrikam-health": [
        {
            "name": "FH-DC01",
            "configuration_type": "Server",
            "status": "Active",
            "model": "Cisco UCS C240 M6",
            "serial_number": "WZP28491ABCD",
            "primary_ip": "10.30.2.10",
            "hostname": "FH-DC01",
            "operating_system": "Windows Server 2022 Datacenter",
            "cpu": "2 × Intel Xeon Gold 6338 (32c/64t)",
            "ram": "256 GB DDR4 ECC",
            "storage": "8 × 3.84 TB SSD (RAID 10)",
            "purchased_at": days_from_now(-380),
            "warranty_expires_at": days_from_now(400),
            "description": "Records server hosting the clinical records application and the SQL backend.",
            "notes": (
                "PHI system. All admin access through the jump host with session recording. "
                "BitLocker + TPM on all volumes; keys escrowed with compliance."
            ),
            "tags": ["server", "phi", "critical", "hipaa"],
            "related_ids": rel("passwords", "Fabrikam Domain Admin")
            + rel("documents", "Vendor Escalation Matrix"),
            "_created_days": 180,
            "_updated_days": 7,
        },
        {
            "name": "Clinical Records SaaS (HealthRecords Cloud)",
            "configuration_type": "Cloud Service",
            "status": "Active",
            "url": "https://fabrikam.healthrecords.app",
            "account_owner": "renee.duval@fabrikamhealth.com",
            "plan": "Enterprise — 140 clinician seats",
            "renewal_date": days_from_now(58),
            "description": "Primary electronic health record platform for all three clinics.",
            "notes": (
                "BAA on file. SSO via Entra ID, SCIM provisioning enabled. "
                "Downtime communications come from the vendor status page."
            ),
            "tags": ["cloud", "ehr", "phi", "hipaa", "critical"],
            "related_ids": rel("documents", "Vendor Escalation Matrix")
            + rel("contacts", "Renee Duval")
            + rel("networks", "Fabrikam Clinical VLAN 30"),
            "_created_days": 170,
            "_updated_days": 11,
        },
        {
            "name": "FH-NAS-BACKUP",
            "configuration_type": "NAS",
            "status": "Active",
            "model": "QNAP TS-873A",
            "serial_number": "Q23AB99117",
            "primary_ip": "10.30.2.30",
            "hostname": "FH-NAS-BACKUP",
            "capacity_tb": 36,
            "operating_system": "QTS 5.1.5",
            "purchased_at": days_from_now(-300),
            "warranty_expires_at": days_from_now(260),
            "description": "Immutable local backup repository (8 × 8 TB, RAID 6) plus weekly cloud copy.",
            "notes": "Snapshots locked for 14 days. Ransomware protection enabled at the share level.",
            "tags": ["nas", "backup", "immutable", "hipaa"],
            "related_ids": rel("flexible_assets", "Fabrikam — Veeam Clinical Nightly")
            + rel("networks", "Fabrikam Clinical VLAN 30")
            + rel("vendors", "Veeam Software"),
            "_created_days": 160,
            "_updated_days": 26,
        },
    ],
}

# ---------------------------------------------------------------------------
# passwords
# ---------------------------------------------------------------------------
PASSWORDS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Northwind Domain Administrator",
            "password_folder": "Domain",
            "username": "NORTHWIND\\svc-admin",
            "password": "Tr0ub4dor&3-NW!2026",
            "otp_secret": "JBSWY3DPEHPK3PXP",
            "password_url": "https://nw-dc01.northwind.local",
            "description": "Break-glass domain admin used for DC maintenance only.",
            "password_notes": "Rotate every 180 days. Vault audit log is reviewed monthly.",
            "tags": ["domain-admin", "break-glass", "mfa"],
            "related_ids": rel("configurations", "NW-DC01", "NW-DC02"),
            "_created_days": 300,
            "_updated_days": 25,
        },
        {
            "name": "FortiGate Edge Admin",
            "password_folder": "Firewall",
            "username": "admin",
            "password": "F0rt1-Edge!nw-8842",
            "password_url": "https://10.10.1.1:8443",
            "description": "Local admin on the FortiGate 100F (MFA enforced).",
            "password_notes": "Also has an LDAP-linked read-only account for the service desk.",
            "tags": ["firewall", "network", "admin"],
            "related_ids": rel("configurations", "NW-EDGE-FW01"),
            "_created_days": 280,
            "_updated_days": 40,
        },
        {
            "name": "NW-DC01 Local Administrator",
            "password_folder": "Local Admin",
            "username": "NW-DC01\\Administrator",
            "password": "L0cal-Adm!n-NWDC01",
            "description": "Local administrator on the primary domain controller.",
            "password_notes": "LAPS-managed on workstations, but servers use this static account.",
            "tags": ["local-admin", "server"],
            "related_ids": rel("configurations", "NW-DC01", "NW-WS-RECEPTION"),
            "_created_days": 250,
            "_updated_days": 95,
        },
        {
            "name": "Northwind Guest Wi-Fi",
            "password_folder": "Wi-Fi",
            "username": "guest",
            "password": "MarineDrive-Guest-2026",
            "description": "Pre-shared key for the guest SSID in the Bellingham lobby.",
            "password_notes": "Rotated quarterly. Printed cards are kept at reception.",
            "tags": ["wifi", "guest"],
            "related_ids": rel("networks", "Northwind HQ LAN"),
            "_created_days": 120,
            "_updated_days": 30,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Contoso Domain Admin (Azure AD)",
            "password_folder": "Domain",
            "username": "admin.aisha@contoso.co.uk",
            "password": "C0nt0s0-Adm!n-9f42",
            "otp_secret": "KRSXG5CTMVRXEZLUKRSXG5CTMVRXEZLU",
            "password_url": "https://entra.microsoft.com",
            "description": "Entra ID Global Administrator (cloud-only, PIM eligible).",
            "password_notes": "Activate the role through PIM for a maximum of 4 hours.",
            "tags": ["domain-admin", "azure-ad", "mfa"],
            "related_ids": rel("configurations", "CT-SQL01", "Veeam Backup & Replication"),
            "_created_days": 260,
            "_updated_days": 14,
        },
        {
            "name": "Sophos XGS Admin",
            "password_folder": "Firewall",
            "username": "admin",
            "password": "S0ph0s!XGS-2100-ct",
            "password_url": "https://10.20.5.1:4444",
            "description": "Firewall admin for the Manchester edge device.",
            "password_notes": "MFA via Sophos Authenticator, enrolled on Aisha's phone and the MSP vault.",
            "tags": ["firewall", "admin", "mfa"],
            "related_ids": rel("configurations", "CT-FW01"),
            "_created_days": 240,
            "_updated_days": 51,
        },
        {
            "name": "Contoso Website CMS",
            "password_folder": "Website",
            "username": "contoso-admin",
            "password": "W0rdPr3ss!ct-2026adm",
            "password_url": "https://contoso.co.uk/wp-admin",
            "description": "WordPress administrator for contoso.co.uk (Kinsta hosting).",
            "password_notes": "Staging site uses the same account name with a different password.",
            "tags": ["website", "wordpress"],
            "related_ids": rel("websites", "Contoso Ltd Website"),
            "_created_days": 200,
            "_updated_days": 60,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Fabrikam Domain Admin",
            "password_folder": "Domain",
            "username": "FABRIKAM\\dana.admin",
            "password": "F@br1kam-Adm1n-phi!71",
            "password_url": "https://fh-dc01.fabrikam.local",
            "description": "Domain administrator for the clinical domain (PHI systems).",
            "password_notes": "Session recording mandatory. Access requests go through Tomás Herrera.",
            "tags": ["domain-admin", "phi", "hipaa"],
            "related_ids": rel("configurations", "FH-DC01", "FH-NAS-BACKUP"),
            "_created_days": 160,
            "_updated_days": 12,
        },
        {
            "name": "Fabrikam Local Admin (Workstations)",
            "password_folder": "Local Admin",
            "username": "FH-WS\\svc-localadmin",
            "password": "L0calAdm!n-FH-2026",
            "description": "Local administrator used by the endpoint management tool on clinic PCs.",
            "password_notes": "Rotated by Intune LAPS; this copy is the documented fallback.",
            "tags": ["local-admin", "workstation"],
            "related_ids": rel("configurations", "FH-DC01"),
            "_created_days": 140,
            "_updated_days": 36,
        },
        {
            "name": "Fabrikam Staff Wi-Fi",
            "password_folder": "Wi-Fi",
            "username": "FH-Staff",
            "password": "HealthPark-Staff-2F!9",
            "description": "WPA2-Enterprise SSID for clinic staff devices (RADIUS via NPS).",
            "password_notes": "The PSK below is only for legacy label printers; staff use certificates.",
            "tags": ["wifi", "radius"],
            "related_ids": rel("networks", "Fabrikam Clinical VLAN 30"),
            "_created_days": 110,
            "_updated_days": 22,
        },
    ],
}

# ---------------------------------------------------------------------------
# domains and certificates
# ---------------------------------------------------------------------------
DOMAINS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "northwindtraders.com",
            "registrar": "Cloudflare Registrar",
            "registered_at": days_from_now(-3650),
            "expires_at": days_from_now(18),
            "auto_renew": False,
            "dns_provider": "Cloudflare",
            "nameservers": "ada.ns.cloudflare.com\nrustam.ns.cloudflare.com",
            "description": "Primary public domain for the Northwind storefront and email.",
            "notes": "Auto-renew was switched off during the migration — card on file has expired. "
            "URGENT: renew before expiry or the storefront goes dark.",
            "tags": ["primary", "expiring-soon", "renew-now"],
            "related_ids": rel("websites", "Northwind Traders Storefront")
            + rel("ssl_certificates", "portal.northwindtraders.com"),
            "_created_days": 350,
            "_updated_days": 2,
        },
        {
            "name": "northwind-supply.net",
            "registrar": "Namecheap",
            "registered_at": days_from_now(-1900),
            "expires_at": days_from_now(402),
            "auto_renew": True,
            "dns_provider": "Namecheap BasicDNS",
            "nameservers": "dns1.registrar-servers.com\ndns2.registrar-servers.com",
            "description": "Supplier ordering portal (legacy), redirects to northwindtraders.com.",
            "notes": "Keep registered for email forwarding; no active hosting.",
            "tags": ["redirect", "legacy"],
            "_created_days": 300,
            "_updated_days": 180,
        },
    ],
    "contoso-ltd": [
        {
            "name": "contoso.co.uk",
            "registrar": "123-Reg",
            "registered_at": days_from_now(-4100),
            "expires_at": days_from_now(27),
            "auto_renew": True,
            "dns_provider": "Cloudflare",
            "nameservers": "kim.ns.cloudflare.com\nwalt.ns.cloudflare.com",
            "description": "Primary UK domain; site, email and Microsoft 365 verification records.",
            "notes": "Auto-renew on, but the saved card expires this quarter — confirm with Chloe.",
            "tags": ["primary", "expiring-soon", "uk"],
            "related_ids": rel("websites", "Contoso Ltd Website")
            + rel("ssl_certificates", "www.contoso.co.uk"),
            "_created_days": 285,
            "_updated_days": 6,
        },
        {
            "name": "contoso-manufacturing.com",
            "registrar": "Gandi",
            "registered_at": days_from_now(-2100),
            "expires_at": days_from_now(220),
            "auto_renew": True,
            "dns_provider": "Gandi LiveDNS",
            "nameservers": "ns1.gandi.net\nns2.gandi.net",
            "description": "Marketing microsite and email domain for the export division.",
            "notes": "DKIM keys were rotated in the summer; keep both selectors published.",
            "tags": ["marketing", "email"],
            "_created_days": 270,
            "_updated_days": 130,
        },
    ],
    "fabrikam-health": [
        {
            "name": "fabrikamhealth.com",
            "registrar": "Amazon Registrar",
            "registered_at": days_from_now(-2400),
            "expires_at": days_from_now(150),
            "auto_renew": True,
            "dns_provider": "AWS Route 53",
            "nameservers": "ns-2048.awsdns-64.co.uk\nns-1184.awsdns-19.org",
            "description": "Public healthcare domain: clinic sites, patient portal and email.",
            "notes": "HSTS preloaded. DNSSEC enabled — coordinate DS changes with Route 53.",
            "tags": ["primary", "healthcare", "dnssec"],
            "related_ids": rel("ssl_certificates", "remote.fabrikamhealth.com"),
            "_created_days": 200,
            "_updated_days": 46,
        },
    ],
}

SSL_CERTS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "portal.northwindtraders.com",
            "common_name": "portal.northwindtraders.com",
            "issuer": "Let's Encrypt (R11)",
            "valid_from": days_from_now(-69),
            "valid_to": days_from_now(21),
            "san": "portal.northwindtraders.com\nwww.portal.northwindtraders.com",
            "status": "Active",
            "description": "Certificate on the customer portal (Cloudflare origin, auto-renew via ACME).",
            "notes": "Auto-renewal hook runs on the 1st; verify the HTTP-01 challenge path still resolves.",
            "tags": ["letsencrypt", "portal", "expiring-soon"],
            "related_ids": rel("domains", "northwindtraders.com"),
            "_created_days": 100,
            "_updated_days": 12,
        },
        {
            "name": "mail.northwindtraders.com",
            "common_name": "mail.northwindtraders.com",
            "issuer": "Let's Encrypt (R10)",
            "valid_from": days_from_now(-99),
            "valid_to": days_from_now(-9),
            "san": "mail.northwindtraders.com\nautodiscover.northwindtraders.com",
            "status": "Expired",
            "description": "SMTP/IMAP certificate for the on-prem mail relay.",
            "notes": "Renewal failed because port 80 is blocked at the edge. Use DNS-01 next time.",
            "tags": ["letsencrypt", "mail", "expired"],
            "related_ids": rel("domains", "northwindtraders.com"),
            "_created_days": 160,
            "_updated_days": 9,
        },
    ],
    "contoso-ltd": [
        {
            "name": "www.contoso.co.uk",
            "common_name": "www.contoso.co.uk",
            "issuer": "DigiCert Global G2 TLS RSA SHA256",
            "valid_from": days_from_now(-155),
            "valid_to": days_from_now(210),
            "san": "www.contoso.co.uk\ncontoso.co.uk\nshop.contoso.co.uk",
            "status": "Active",
            "description": "EV-style OV certificate for the WordPress site on Kinsta.",
            "notes": "Managed by Kinsta; renewal is included in the hosting plan.",
            "tags": ["digicert", "website"],
            "related_ids": rel("websites", "Contoso Ltd Website"),
            "_created_days": 150,
            "_updated_days": 40,
        },
    ],
    "fabrikam-health": [
        {
            "name": "remote.fabrikamhealth.com",
            "common_name": "remote.fabrikamhealth.com",
            "issuer": "GlobalSign AlphaSSL",
            "valid_from": days_from_now(-200),
            "valid_to": days_from_now(165),
            "san": "remote.fabrikamhealth.com\nportal.fabrikamhealth.com",
            "status": "Active",
            "description": "Patient-facing portal and clinician remote access gateway.",
            "notes": "Pinned in the mobile app — do not change the CA without app coordination.",
            "tags": ["globalsign", "portal", "phi"],
            "related_ids": rel("domains", "fabrikamhealth.com"),
            "_created_days": 190,
            "_updated_days": 33,
        },
    ],
}

# ---------------------------------------------------------------------------
# networks, vendors, websites
# ---------------------------------------------------------------------------
NETWORKS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Northwind HQ LAN",
            "network_type": "LAN",
            "subnet": "10.10.1.0/24",
            "gateway": "10.10.1.1",
            "vlan_id": 10,
            "dhcp_range": "10.10.1.100 – 10.10.1.199 (NW-DC01)",
            "description": "Staff wired/wireless LAN at Bellingham HQ; DHCP and DNS on NW-DC01.",
            "notes": (
                "Reservations live in DHCP for the printers and the NAS. "
                "The FortiGate relays DHCP for the guest VLAN."
            ),
            "tags": ["lan", "hq", "dhcp"],
            "related_ids": rel("configurations", "NW-EDGE-FW01", "NW-DC01"),
            "_created_days": 330,
            "_updated_days": 24,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Contoso Works LAN",
            "network_type": "LAN",
            "subnet": "10.20.5.0/24",
            "gateway": "10.20.5.1",
            "vlan_id": 5,
            "dhcp_range": "10.20.5.100 – 10.20.5.220 (CT-FW01)",
            "description": "Office and production LAN; VLAN 6 is the 10.20.6.0/24 CAD segment.",
            "notes": "Two WAN links: fibre 500/500 primary, FTTC 80/20 failover with SD-WAN rules.",
            "tags": ["lan", "factory", "sd-wan"],
            "related_ids": rel("configurations", "CT-FW01", "CT-CAD-WS07"),
            "_created_days": 270,
            "_updated_days": 15,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Fabrikam Clinical VLAN 30",
            "network_type": "VLAN",
            "subnet": "10.30.2.0/24",
            "gateway": "10.30.2.1",
            "vlan_id": 30,
            "dhcp_range": "10.30.2.50 – 10.30.2.200",
            "description": "Clinical workstation and records-server segment (PHI).",
            "notes": (
                "Segmented from guest and staff Wi-Fi. Only the jump host may reach "
                "FH-DC01 on 3389; all other RDP is blocked at the core."
            ),
            "tags": ["vlan", "phi", "hipaa", "segmented"],
            "related_ids": rel("configurations", "FH-DC01", "FH-NAS-BACKUP")
            + rel("passwords", "Fabrikam Staff Wi-Fi"),
            "_created_days": 190,
            "_updated_days": 20,
        },
    ],
}

VENDORS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Dell Technologies",
            "account_number": "NW-DELL-4471902",
            "support_phone": "+1 800 555 3355",
            "support_email": "support@dell.example.com",
            "support_url": "https://www.dell.com/support/home",
            "contract_expires_at": days_from_now(75),
            "description": "Server, workstation and ProSupport hardware maintenance.",
            "notes": "ProSupport Plus on NW-DC01/DC02. Service tag lookups use the serial numbers in Configurations.",
            "tags": ["hardware", "warranty", "prosupport"],
            "related_ids": rel("configurations", "NW-DC01", "NW-DC02"),
            "_created_days": 320,
            "_updated_days": 28,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Veeam Software",
            "account_number": "FH-VEEM-88201",
            "support_phone": "+1 614 555 0199",
            "support_email": "renewals@veeam.example.com",
            "support_url": "https://www.veeam.com/support.html",
            "contract_expires_at": days_from_now(40),
            "description": "Backup licensing and 24/7 support for the clinical backup estate.",
            "notes": "Renewal quote references 6 VUL sockets; P.O. required before the expiry date.",
            "tags": ["backup", "licensing", "expiring-soon"],
            "related_ids": rel("configurations", "FH-NAS-BACKUP"),
            "_created_days": 180,
            "_updated_days": 13,
        },
    ],
}

WEBSITES: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Northwind Traders Storefront",
            "url": "https://www.northwindtraders.com",
            "hosting_provider": "WP Engine",
            "cms": "WordPress 6.7 + WooCommerce",
            "admin_url": "https://www.northwindtraders.com/wp-admin",
            "status": "Active",
            "description": "Public storefront and B2B ordering portal.",
            "notes": "Cloudflare in front of WP Engine. Deploys go through the MSP staging site first.",
            "tags": ["wordpress", "ecommerce", "public"],
            "related_ids": rel("domains", "northwindtraders.com")
            + rel("ssl_certificates", "portal.northwindtraders.com"),
            "_created_days": 250,
            "_updated_days": 17,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Contoso Ltd Website",
            "url": "https://www.contoso.co.uk",
            "hosting_provider": "Kinsta",
            "cms": "WordPress 6.6",
            "admin_url": "https://contoso.co.uk/wp-admin",
            "status": "Active",
            "description": "Corporate site with a product catalogue and careers section.",
            "notes": "Forms post to the CRM webhook; the spam filter needs review each quarter.",
            "tags": ["wordpress", "corporate"],
            "related_ids": rel("domains", "contoso.co.uk")
            + rel("ssl_certificates", "www.contoso.co.uk"),
            "_created_days": 240,
            "_updated_days": 45,
        },
    ],
}

# ---------------------------------------------------------------------------
# flexible asset types and their records
# ---------------------------------------------------------------------------
FLEXIBLE_ASSET_TYPES: list[dict] = [
    {
        "id": "fat_certificate_of_insurance",
        "name": "Certificate of Insurance",
        "icon": "shield",
        "description": "Public liability and professional indemnity cover held by each client.",
        "fields": [
            {
                "name": "policy_number",
                "label": "Policy Number",
                "kind": "text",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "insurer",
                "label": "Insurer",
                "kind": "text",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "coverage_limit",
                "label": "Coverage Limit",
                "kind": "text",
                "in_table": False,
                "width": "half",
                "options": [],
            },
            {
                "name": "effective_date",
                "label": "Effective From",
                "kind": "date",
                "in_table": False,
                "width": "half",
                "options": [],
            },
            {
                "name": "renewal_date",
                "label": "Renewal Date",
                "kind": "date",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "certificate_notes",
                "label": "Notes",
                "kind": "textarea",
                "in_table": False,
                "width": "full",
                "options": [],
            },
        ],
        "_created_days": 330,
        "_updated_days": 95,
    },
    {
        "id": "fat_software_licence",
        "name": "Software Licence",
        "icon": "file-text",
        "description": "Subscription and perpetual licences with renewal dates and seat counts.",
        "fields": [
            {
                "name": "product",
                "label": "Product",
                "kind": "text",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "licence_vendor",
                "label": "Vendor",
                "kind": "text",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "licence_key",
                "label": "Licence Key",
                "kind": "text",
                "in_table": False,
                "width": "half",
                "options": [],
            },
            {
                "name": "seats",
                "label": "Seats",
                "kind": "number",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "renewal_date",
                "label": "Renewal Date",
                "kind": "date",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "annual_cost",
                "label": "Annual Cost",
                "kind": "text",
                "in_table": False,
                "width": "half",
                "options": [],
            },
        ],
        "_created_days": 300,
        "_updated_days": 34,
    },
    {
        "id": "fat_backup_job",
        "name": "Backup Job",
        "icon": "hard-drive",
        "description": "One record per protected system: schedule, retention and last result.",
        "fields": [
            {
                "name": "protected_system",
                "label": "Protected System",
                "kind": "text",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "schedule",
                "label": "Schedule",
                "kind": "select",
                "in_table": True,
                "width": "half",
                "options": ["Hourly", "Every 4 hours", "Daily", "Weekly"],
            },
            {
                "name": "retention_days",
                "label": "Retention (days)",
                "kind": "number",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "last_run",
                "label": "Last Run",
                "kind": "datetime",
                "in_table": True,
                "width": "half",
                "options": [],
            },
            {
                "name": "last_status",
                "label": "Last Status",
                "kind": "select",
                "in_table": True,
                "width": "half",
                "options": ["Success", "Warning", "Failed"],
            },
            {
                "name": "target_repository",
                "label": "Target Repository",
                "kind": "text",
                "in_table": False,
                "width": "full",
                "options": [],
            },
        ],
        "_created_days": 200,
        "_updated_days": 8,
    },
]

FLEXIBLE_ASSETS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Northwind — Public Liability (2026)",
            "flexible_asset_type_id": "fat_certificate_of_insurance",
            "flexible_asset_type_name": "Certificate of Insurance",
            "policy_number": "HFD-4471-2026",
            "insurer": "The Hartford",
            "coverage_limit": "$2,000,000 per occurrence / $4,000,000 aggregate",
            "effective_date": days_from_now(-210),
            "renewal_date": days_from_now(155),
            "certificate_notes": "Certificate holder must list the MSP as additional insured.",
            "tags": ["insurance", "compliance"],
            "related_ids": rel("contacts", "Priya Raman"),
            "_created_days": 210,
            "_updated_days": 72,
        },
        {
            "name": "Northwind — Microsoft 365 Business Premium",
            "flexible_asset_type_id": "fat_software_licence",
            "flexible_asset_type_name": "Software Licence",
            "product": "Microsoft 365 Business Premium",
            "licence_vendor": "Microsoft (CSP)",
            "licence_key": "M365-BP-48SEAT-NW-2026",
            "seats": 48,
            "renewal_date": days_from_now(9),
            "annual_cost": "$10,560 / year",
            "tags": ["licence", "microsoft-365", "expiring-soon"],
            "related_ids": rel("configurations", "Microsoft 365 — Northwind Tenant"),
            "_created_days": 200,
            "_updated_days": 2,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Contoso — Employers Liability & PI",
            "flexible_asset_type_id": "fat_certificate_of_insurance",
            "flexible_asset_type_name": "Certificate of Insurance",
            "policy_number": "AXA-UK-9920-EL",
            "insurer": "AXA Commercial",
            "coverage_limit": "£10,000,000 employers liability / £5,000,000 PI",
            "effective_date": days_from_now(-120),
            "renewal_date": days_from_now(245),
            "certificate_notes": "PDF certificate filed with the contract pack; renewal handled by Chloe.",
            "tags": ["insurance", "uk", "compliance"],
            "related_ids": [],
            "_created_days": 150,
            "_updated_days": 44,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Fabrikam — Veeam Clinical Nightly",
            "flexible_asset_type_id": "fat_backup_job",
            "flexible_asset_type_name": "Backup Job",
            "protected_system": "FH-DC01 (clinical records + SQL)",
            "schedule": "Daily",
            "retention_days": 35,
            "last_run": iso(utcnow() - timedelta(hours=9)),
            "last_status": "Success",
            "target_repository": "FH-NAS-BACKUP (immutable) + Wasabi offsite copy",
            "tags": ["backup", "phi", "hipaa", "veeam"],
            "related_ids": rel("configurations", "FH-DC01", "FH-NAS-BACKUP"),
            "_created_days": 160,
            "_updated_days": 1,
        },
    ],
}

# ---------------------------------------------------------------------------
# documents (metadata here, long-form markdown bodies below)
# ---------------------------------------------------------------------------
DOCUMENTS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "Client Onboarding Runbook",
            "folder": "Onboarding",
            "description": "End-to-end onboarding steps for a new Northwind-style managed client.",
            "tags": ["onboarding", "runbook", "standard"],
            "related_ids": rel("contacts", "Dana Whitmore", "Marcus Bell")
            + rel("locations", "Northwind HQ & Main Warehouse"),
            "_created_days": 340,
            "_updated_days": 26,
        },
        {
            "name": "Network Overview",
            "folder": "Network",
            "description": "Addressing, VLANs, circuits and wireless for the Bellingham site.",
            "tags": ["network", "documentation", "reference"],
            "related_ids": rel("networks", "Northwind HQ LAN")
            + rel("configurations", "NW-EDGE-FW01", "NW-DC01"),
            "_created_days": 300,
            "_updated_days": 9,
        },
        {
            "name": "Backup & Restore Procedure",
            "folder": "Procedures",
            "description": "Veeam job schedule, retention, verification and step-by-step restores.",
            "tags": ["backup", "restore", "procedure", "veeam"],
            "related_ids": rel("configurations", "NW-DC02", "NW-FS01"),
            "_created_days": 270,
            "_updated_days": 4,
        },
        {
            "name": "Firewall Rules Summary",
            "folder": "Security",
            "description": "Documented FortiGate policy set, NAT, VPN tunnels and review cadence.",
            "tags": ["firewall", "security", "fortigate"],
            "related_ids": rel("configurations", "NW-EDGE-FW01")
            + rel("passwords", "FortiGate Edge Admin"),
            "_created_days": 250,
            "_updated_days": 12,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Disaster Recovery Plan",
            "folder": "Disaster Recovery",
            "description": "RTO/RPO targets, call tree and recovery steps for the Manchester works.",
            "tags": ["dr", "bcp", "erp", "critical"],
            "related_ids": rel("configurations", "CT-SQL01", "Veeam Backup & Replication")
            + rel("contacts", "Oliver Grant", "Aisha Khan"),
            "_created_days": 220,
            "_updated_days": 15,
        },
        {
            "name": "New Starter Checklist",
            "folder": "Onboarding",
            "description": "Day-one IT checklist for Contoso office and production starters.",
            "tags": ["onboarding", "checklist", "hr"],
            "related_ids": rel("configurations", "CT-CAD-WS07")
            + rel("passwords", "Contoso Domain Admin (Azure AD)"),
            "_created_days": 180,
            "_updated_days": 38,
        },
    ],
    "fabrikam-health": [
        {
            "name": "Vendor Escalation Matrix",
            "folder": "Procedures",
            "description": "Who to call, in what order, for each clinical vendor and circuit.",
            "tags": ["vendor", "escalation", "support"],
            "related_ids": rel("vendors", "Veeam Software")
            + rel("configurations", "Clinical Records SaaS (HealthRecords Cloud)"),
            "_created_days": 170,
            "_updated_days": 21,
        },
        {
            "name": "Wi-Fi & Guest Access",
            "folder": "Network",
            "description": "SSIDs, RADIUS, guest portal and PSK rotation for the clinics.",
            "tags": ["wifi", "guest", "network", "hipaa"],
            "related_ids": rel("networks", "Fabrikam Clinical VLAN 30")
            + rel("passwords", "Fabrikam Staff Wi-Fi"),
            "_created_days": 140,
            "_updated_days": 7,
        },
    ],
}

DOC_BODIES: dict[str, str] = {}

DOC_BODIES["Client Onboarding Runbook"] = """# Client Onboarding Runbook

**Owner:** Service Delivery · **Applies to:** all new managed clients (Northwind template)
**Last reviewed:** this quarter · **Review cadence:** every 6 months

## 1. Purpose

This runbook takes a signed client from "contract countersigned" to "fully documented and
monitored" in ten working days. It is the checklist the onboarding engineer works through and
the evidence pack the account manager reviews before the first monthly service review.

## 2. Roles and responsibilities

| Role | Person (Northwind) | Responsibility |
| --- | --- | --- |
| Account Manager | Marcus Bell (sponsor) | Commercials, kick-off, monthly reviews |
| Onboarding Engineer | MSP delivery team | Discovery, documentation, tooling rollout |
| Technical Contact | Dana Whitmore | Access, approvals, staff comms |
| Security Reviewer | MSP security team | MFA, backup and firewall validation |
| Billing Contact | Priya Raman | Licensing, P.O. numbers, renewals |

## 3. Phase plan and SLAs

| Phase | Days | Output | SLA |
| --- | --- | --- | --- |
| Kick-off & access | 1–2 | Signed access matrix, break-glass accounts | 2 business days |
| Discovery | 2–5 | Configuration + network inventory in the vault | 5 business days |
| Tooling rollout | 3–7 | RMM agent, EDR, backup jobs, monitoring | 7 business days |
| Documentation | 5–9 | Runbooks, network overview, credential vault | 9 business days |
| Handover | 10 | Service review pack and sign-off | 10 business days |

## 4. Phase 1 — Kick-off and access

- [ ] Confirm the technical and billing contacts and record them in **Contacts**
- [ ] Collect the signed access matrix (who may hold admin rights)
- [ ] Create the client folder and organisation record, with tags
- [ ] Create break-glass domain admin credentials in **Passwords → Domain**
- [ ] Enable MFA on every administrative account before any other work
- [ ] Record the escalation path and after-hours number in this document

> Never store credentials in email or chat. Everything goes into the vault, with the
> folder set correctly so the service desk can find it during an incident.

## 5. Phase 2 — Discovery

- [ ] Export the current asset list from the incumbent RMM or Active Directory
- [ ] Walk the site and confirm physical assets (servers, firewall, NAS, switches, APs)
- [ ] Capture serial numbers, warranty dates and primary IPs for every device
- [ ] Map subnets, VLANs, gateways and DHCP scopes into **Networks**
- [ ] Record domain registrars, expiry dates and nameservers in **Domains**
- [ ] Inventory every certificate and its expiry in **SSL Certificates**
- [ ] Photograph the comms cabinet and attach the photos to the organisation

## 6. Phase 3 — Tooling rollout

| Tool | Target | Acceptance check |
| --- | --- | --- |
| RMM agent | Every server and workstation | Device checks in, patching policy applied |
| EDR | Every server and workstation | Sensor healthy, test detection raised |
| Backup | Servers + Microsoft 365 | One successful full + incremental, test restore |
| Monitoring | Firewall, servers, NAS | Alerts routed to the on-call queue |
| DNS filtering | All sites | Policy applied, bypass accounts documented |

## 7. Phase 4 — Documentation standard

Every document must have: a title, an owner, a last-reviewed date, a table of contents for
anything longer than two screens, and copy-pasteable commands in fenced code blocks.

- [ ] Network Overview published
- [ ] Backup & Restore Procedure published **and proven by a test restore**
- [ ] Firewall Rules Summary published
- [ ] Credential vault complete, folders assigned, OTP secrets stored where MFA applies
- [ ] Vendor escalation matrix published

## 8. Phase 5 — Handover and sign-off

| Item | Evidence | Signed by |
| --- | --- | --- |
| Asset inventory | Vault export (CSV) | Onboarding engineer |
| Backup proof | Restore test log | Security reviewer |
| Credential audit | Vault report, no shared accounts | Security reviewer |
| Service review | Slide deck + open risks | Account manager + client sponsor |

## 9. Common pitfalls

1. **Warranty dates missing.** Half of the discovery value is replacing kit before it fails.
2. **Certificates forgotten.** Add every hostname, not just the main site.
3. **Auto-renew off.** Always check the registrar, not just the DNS provider.
4. **No test restore.** A backup that has never been restored is a hope, not a backup.
"""

DOC_BODIES["Network Overview"] = """# Network Overview — Northwind Traders

**Site:** 4820 Marine Drive, Bellingham WA · **Last updated:** after the January switch refresh
**Maintained by:** MSP network team · **Client contact:** Dana Whitmore

## 1. WAN and circuits

| Circuit | Provider | Speed | Purpose | Static IP |
| --- | --- | --- | --- | --- |
| Fibre primary | CenturyLink | 500/500 Mbps | All traffic, IPsec to MSP | 203.0.113.24 |
| LTE failover | Verizon | 50/10 Mbps | Automatic failover (FortiGate SD-WAN) | DHCP |
| Backup DSL | Legacy | 20/5 Mbps | Decommissioned, contract ending | 198.51.100.9 |

## 2. VLANs and addressing

| VLAN | Name | Subnet | Gateway | DHCP | Notes |
| --- | --- | --- | --- | --- | --- |
| 10 | HQ LAN | 10.10.1.0/24 | 10.10.1.1 | NW-DC01 .100–.199 | Staff wired + corporate Wi-Fi |
| 20 | Warehouse | 10.10.20.0/24 | 10.10.20.1 | FortiGate .50–.240 | Scanners, label printers, WMS |
| 30 | Servers | 10.10.30.0/24 | 10.10.30.1 | Static only | DCs, NAS |
| 40 | Guest | 10.10.40.0/24 | 10.10.40.1 | FortiGate .10–.250 | Client isolation on |
| 50 | Voice | 10.10.50.0/24 | 10.10.50.1 | FortiGate .10–.200 | Phones, QoS DSCP EF |

## 3. Core infrastructure

| Host | Role | Address | Notes |
| --- | --- | --- | --- |
| NW-EDGE-FW01 | Edge firewall / VPN | 10.10.1.1 | FortiGate 100F, FortiOS 7.4.4 |
| NW-CORE-SW1 | Core switch | 10.10.1.2 | 48-port PoE+, LACP to firewall |
| NW-DC01 | AD DS, DNS, DHCP, files | 10.10.1.10 | Windows Server 2022 |
| NW-DC02 | Secondary DC, backup repo | 10.10.1.11 | Windows Server 2019 |
| NW-FS01 | NAS (24 TB SHR-2) | 10.10.1.20 | Backups + WMS shares |
| NW-AP-LOBBY | Wireless AP | 10.10.1.31 | Guest + corporate SSIDs |

## 4. DNS and DHCP

- **Internal DNS:** NW-DC01 (primary), NW-DC02 (secondary). Forwarders: 1.1.1.1, 9.9.9.9.
- **DHCP:** NW-DC01 serves VLANs 10 and 30; the FortiGate serves 20, 40 and 50.
- **Reservations:** all printers, the NAS, the APs and the warehouse scanners.
- **Lease time:** 8 hours on VLAN 10, 2 hours on guest.

## 5. Wireless

| SSID | VLAN | Security | Purpose |
| --- | --- | --- | --- |
| NW-Corp | 10 | WPA2-Enterprise (NPS) | Staff laptops and phones |
| NW-Warehouse | 20 | WPA2-PSK (rotated quarterly) | Handheld scanners |
| NW-Guest | 40 | Captive portal, daily code | Visitors |

## 6. IPsec VPN

| Tunnel | Peer | Interesting traffic | Phase 2 lifetime |
| --- | --- | --- | --- |
| MSP-CORE | 203.0.113.90 (MSP) | 10.10.0.0/16 ⇄ 172.16.0.0/16 | 3600 s |
| NW-WHSE | 203.0.113.51 (secondary warehouse) | 10.10.1.0/24 ⇄ 10.10.90.0/24 | 3600 s |

## 7. Monitoring and known issues

- FortiGate and both DCs are monitored for ping, disk, CPU and service health every 60 seconds.
- The NAS volume is at 71% — a capacity plan is with the client.
- Port 25 outbound is blocked except for the mail relay; do not open it for scanners.

## 8. Change history

| Date | Change | By |
| --- | --- | --- |
| This quarter | FortiOS 7.4.4 upgrade on the edge firewall | MSP network team |
| Last quarter | Added VLAN 50 for the new phone system | MSP network team |
| Two quarters ago | Replaced access switches at the warehouse | Vendor |
"""

DOC_BODIES["Backup & Restore Procedure"] = """# Backup & Restore Procedure — Northwind Traders

**Scope:** NW-DC01, NW-DC02, NW-FS01, Microsoft 365 · **Owner:** MSP backup team
**RPO:** 24 hours · **RTO:** 4 hours for the file server, 8 hours for a domain controller

## 1. Backup architecture

| Job | Source | Target | Schedule | Retention |
| --- | --- | --- | --- | --- |
| BKP-NW-DC01 | NW-DC01 (system + data) | NW-DC02 repository | Daily 23:00 | 30 days |
| BKP-NW-FS01 | NW-FS01 shares | NW-DC02 + NAS snapshot | Daily 23:30 | 60 days |
| BKP-NW-SQL | QuickBooks company file | NW-DC02 | Daily 00:15 | 30 days |
| BKP-M365 | Exchange Online, SharePoint, OneDrive | Cloud repository | Daily 02:00 | 1 year |

> The Veeam console runs on **NW-DC02**. Credentials are in the vault under
> *Local Admin → NW-DC01 Local Administrator*; the repository uses a dedicated service account.

## 2. Nightly verification

- [ ] Check the Veeam console for failed or warning jobs
- [ ] Confirm the SureBackup verification job passed
- [ ] Check free space on the repository volume (alert under 15%)
- [ ] Confirm the Microsoft 365 job completed all four workloads
- [ ] Log the result in the daily service check ticket

## 3. Full restore — file server share

1. Open the Veeam console on NW-DC02 and choose **Restore → Guest files (Windows)**.
2. Select job `BKP-NW-FS01` and the restore point closest before the data loss.
3. Browse to the share, select the folder, and choose **Restore to original location**.
4. Choose **Keep** for existing files unless the client explicitly asks to overwrite.
5. Verify permissions: the restore preserves ACLs only when the *Restore permissions* box is ticked.
6. Ask the client to open three random files from the restored folder.

## 4. Full restore — domain controller

1. Boot NW-DC01 from the Veeam Recovery Media (ISO attached to the host).
2. Choose **Restore → Entire VM** and select the newest clean restore point.
3. Restore to the same VM container with the network connected but the NIC disabled.
4. Perform an authoritative restore only after confirming the AD database is healthy.
5. Re-enable the NIC, then run `dcdiag /v` and `repadmin /showrepl` on both DCs.
6. Force replication and check DNS records (`dcdiag /test:dns`).

## 5. Restore testing calendar

| Month | Test | Evidence |
| --- | --- | --- |
| January | Single file restore from NW-FS01 | Screenshot + ticket |
| April | Full VM restore of NW-DC01 to an isolated network | Restore log |
| July | Microsoft 365 mailbox restore to a test mailbox | Screenshot |
| October | Bare-metal DR exercise with the client | Signed DR test form |

## 6. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Job fails at 71% | Repository out of space | Free space, then retry from the checkpoint |
| "Cannot create snapshot" | VSS writer timeout | Restart the VSS writers, check disk latency |
| Restore is very slow | 1 GbE link saturated | Restore from the NAS snapshot instead |
| M365 job partial | Throttling from Microsoft | Reduce threads, retry after 30 minutes |

## 7. Change log

| Date | Change | By |
| --- | --- | --- |
| This month | Added immutable snapshot retention of 14 days | MSP backup team |
| Three months ago | Moved repository from USB disks to NW-DC02 | MSP backup team |
"""

DOC_BODIES["Firewall Rules Summary"] = """# Firewall Rules Summary — Northwind Traders

**Device:** NW-EDGE-FW01 (FortiGate 100F, FortiOS 7.4.4) · **Owner:** MSP security team
**Review cadence:** quarterly, or after any change request

## 1. Zones and interfaces

| Zone | Interface | Subnet | Trust |
| --- | --- | --- | --- |
| WAN | wan1 (fibre), wan2 (LTE) | DHCP / 203.0.113.24 | Untrusted |
| LAN | internal1 | 10.10.1.0/24 | Trusted |
| WAREHOUSE | internal2 (VLAN 20) | 10.10.20.0/24 | Trusted |
| SERVERS | internal3 (VLAN 30) | 10.10.30.0/24 | Trusted |
| GUEST | internal4 (VLAN 40) | 10.10.40.0/24 | Low trust |
| VPN | ipsec tunnels | 172.16.0.0/16 | Trusted |

## 2. Policy set (ordered, first match wins)

| ID | Name | Source | Destination | Service | Action |
| --- | --- | --- | --- | --- | --- |
| 10 | LAN-to-WAN | LAN, WAREHOUSE | wan1 | HTTP, HTTPS, DNS | ACCEPT (UTM) |
| 12 | Guest-to-WAN | GUEST | wan1 | HTTP, HTTPS, DNS | ACCEPT (UTM) |
| 15 | Servers-to-WAN | SERVERS | wan1 | HTTPS, NTP, SMTP-relay only | ACCEPT |
| 20 | LAN-to-Servers | LAN | SERVERS | SMB, RDP, DNS, DHCP | ACCEPT |
| 22 | Warehouse-to-Servers | WAREHOUSE | SERVERS | SMB (WMS share only) | ACCEPT |
| 25 | Guest-to-Anything | GUEST | LAN, WAREHOUSE, SERVERS | ALL | DENY |
| 30 | MSP-VPN-to-Servers | ipsec MSP | SERVERS | RDP, SMB, WinRM | ACCEPT |
| 31 | MSP-VPN-to-Network | ipsec MSP | LAN, WAREHOUSE | ICMP, HTTPS | ACCEPT |
| 90 | Explicit deny | ALL | ALL | ALL | DENY (log) |

## 3. NAT and publishing

| Rule | External | Internal | Port | Purpose |
| --- | --- | --- | --- | --- |
| VIP-443 | 203.0.113.24 | 10.10.1.25 | TCP 443 | Customer portal (via Cloudflare) |
| VIP-587 | 203.0.113.24 | 10.10.1.15 | TCP 587 | SMTP submission |
| SNAT | LAN | wan1 | any | Outbound web |

## 4. VPN

| Tunnel | Peer | Auth | Notes |
| --- | --- | --- | --- |
| MSP-CORE | 203.0.113.90 | PSK + local ID | Monitoring and remote support |
| NW-WHSE | 203.0.113.51 | PSK | Secondary warehouse |

## 5. Quarterly review checklist

- [ ] Compare the live policy set with this document; note every drift in the change log
- [ ] Remove rules with zero hit counts for 90 days (after client approval)
- [ ] Confirm the outbound SMTP rule is still limited to the relay
- [ ] Verify firmware is current and the UTM definitions are updating
- [ ] Review admin accounts and MFA enrolment
- [ ] Export the configuration and store it against this asset in the vault

## 6. Change log

| Date | Change | Approved by |
| --- | --- | --- |
| This month | Closed inbound 3389 from the WAN (was open for a vendor) | Dana Whitmore |
| This quarter | Added policy 31 for MSP ICMP monitoring | MSP security lead |
| Last quarter | Upgraded to FortiOS 7.4.4 and re-applied the VIP-443 rule | Dana Whitmore |

> **Rule of thumb:** any *deny* log entry from the GUEST zone to an internal subnet should be
> reviewed weekly. A sudden increase usually means a misconfigured device or a compromised host.
"""

DOC_BODIES["Disaster Recovery Plan"] = """# Disaster Recovery Plan — Contoso Ltd

**Version:** 3.1 · **Owner:** Aisha Khan (Systems Administrator)
**Approved by:** Oliver Grant (Managing Director) · **Next full test:** within 6 months

## 1. Scope and objectives

This plan covers the Manchester works: the ERP/SQL platform, the file server, the network edge
and the Microsoft 365 tenant. It does **not** cover the production line PLCs — those are
maintained by the automation vendor (see the vendor escalation matrix).

| Tier | System | RTO | RPO | Notes |
| --- | --- | --- | --- | --- |
| 1 | ERP database (CT-SQL01) | 4 hours | 15 minutes | Log backups every 15 min |
| 1 | Network edge (CT-FW01) | 2 hours | n/a | Spare firewall pre-staged |
| 2 | File server shares | 8 hours | 24 hours | Veeam, nightly |
| 2 | Microsoft 365 mail | 4 hours | 1 hour | Vendor SLA, cloud-native |
| 3 | CAD workstations | 2 business days | n/a | Rebuild from image |

## 2. Roles during an incident

| Role | Primary | Alternate | Duties |
| --- | --- | --- | --- |
| Incident manager | MSP on-call lead | Aisha Khan | Declares the disaster, runs the bridge |
| Technical lead | MSP escalation engineer | Aisha Khan | Executes recovery steps |
| Comms to staff | Oliver Grant | Chloe Fitzgerald | Status updates every 30 min |
| Comms to customers | Chloe Fitzgerald | Oliver Grant | Order delays, revised dates |
| Compliance/insurance | Oliver Grant | — | Notify insurer within 24 hours |

## 3. Declaration criteria

Declare a disaster when **any** of the following is true:

- The ERP database has been unavailable for more than 60 minutes with no ETA.
- Ransomware is confirmed on more than one server.
- The site is inaccessible (fire, flood, power) for more than 4 hours.
- A Tier 1 system's data is confirmed corrupted beyond the last 24 hours of backups.

## 4. Scenario playbooks

### 4.1 SQL server unavailable

1. Confirm scope: is it the VM, the storage or SQL itself?
2. If the host is lost, restore the VM to the standby host from the latest Veeam restore point.
3. Restore the most recent full backup, then replay transaction logs to the point of failure.
4. Run `DBCC CHECKDB` before releasing the database to users.
5. Validate the ERP client login from two workstations, then announce restoration.

### 4.2 Ransomware

1. Isolate affected hosts at the switch port — do **not** shut them down.
2. Disable the compromised accounts and revoke sessions in Entra ID.
3. Identify the encryption start time from file timestamps.
4. Restore from the immutable repository; never pay and never reuse an infected host.
5. Rebuild from a known-good image, rotate all credentials, then re-introduce hosts in stages.

### 4.3 Site inaccessible

1. Redirect the main number to the MSP service desk.
2. Confirm which staff can work remotely and issue temporary MFA tokens.
3. Bring up the ERP on the cloud standby (restore last night's backup; expect a 4-hour RTO).
4. Notify key customers via the template in the comms folder.

## 5. Communication plan

| Audience | Channel | First message | Cadence |
| --- | --- | --- | --- |
| All staff | Teams "Company Announcements" | Within 30 minutes | Every 60 minutes |
| Directors | Phone bridge | Within 15 minutes | Every 30 minutes |
| Key customers | Email from Chloe | Within 2 hours | Twice daily |
| Insurer | Email + phone | Within 24 hours | As required |

## 6. Recovery checklist

- [ ] Incident declared and bridge opened
- [ ] Scope confirmed and affected hosts isolated
- [ ] Backup integrity confirmed before restore begins
- [ ] Restore executed and validated (CHECKDB, test login)
- [ ] Credentials rotated for every account that could have been exposed
- [ ] Staff and customers informed on schedule
- [ ] Post-incident review booked within 5 business days
- [ ] This document updated with what actually happened

## 7. Test schedule and evidence

| Test | Frequency | Owner | Evidence |
| --- | --- | --- | --- |
| Restore ERP database to an isolated host | Quarterly | MSP | Restore log + CHECKDB output |
| Firewall swap to the spare unit | Annually | MSP | Test record |
| Full DR tabletop with directors | Annually | Oliver Grant | Signed attendance sheet |
| M365 mailbox recovery | Twice yearly | Aisha Khan | Screenshot |
"""

DOC_BODIES["New Starter Checklist"] = """# New Starter Checklist — Contoso Ltd

**Audience:** HR, the line manager and IT · **Owner:** Aisha Khan
**Trigger:** HR raises a starter ticket at least 5 working days before the start date

## 1. Before day one

- [ ] HR confirms the start date, department and line manager
- [ ] Create the Microsoft 365 account and assign the correct licence
- [ ] Add the starter to the correct security groups (never copy another user's groups blindly)
- [ ] Order or image the laptop; join it to Intune and apply the department profile
- [ ] Create the ERP account with the role requested by the line manager
- [ ] Prepare a phone (if the role requires one) and enrol it in Intune
- [ ] Add the starter to the door access list and the fire roll call
- [ ] Book the security awareness training for week one

## 2. System access matrix

| System | Factory operator | Office | Design | Management |
| --- | --- | --- | --- | --- |
| Microsoft 365 (mail, Teams) | Yes | Yes | Yes | Yes |
| ERP — shop floor module | Yes | Yes | No | Yes |
| ERP — finance module | No | Finance only | No | Read only |
| File shares — general | Yes | Yes | Yes | Yes |
| File shares — design | No | No | Yes | Read only |
| CAD workstation | No | No | Yes | No |
| VPN | No | On request | On request | Yes |

## 3. Day one

- [ ] Hand over the laptop, phone and any access cards; record serial numbers
- [ ] Walk through the acceptable-use policy and get it signed
- [ ] Sign in to Microsoft 365 and enrol MFA (Authenticator, number matching)
- [ ] Change the temporary password and confirm the vault record is updated
- [ ] Map the network drives and the printers for the site
- [ ] Introduce the service desk: how to raise a ticket and what counts as urgent
- [ ] Confirm the line manager has booked the role-specific induction

## 4. Week one

- [ ] Complete the security awareness module (phishing, passwords, removable media)
- [ ] Confirm the backup of the starter's OneDrive is in scope
- [ ] Verify the starter appears in the correct Teams channels
- [ ] Review any access requests the starter raises during induction
- [ ] Check in with the line manager at the end of the week

## 5. Leaver process (the mirror image)

| Step | Owner | Timing |
| --- | --- | --- |
| Disable the account and revoke sessions | IT | At the agreed time on the last day |
| Forward mail to the line manager for 30 days | IT | Last day |
| Remove ERP and VPN access | IT | Last day |
| Collect laptop, phone, cards and keys | Line manager | Last day |
| Convert the mailbox to shared, remove the licence | IT | After 30 days |
| Archive the OneDrive content | IT | After 30 days |

## 6. Useful references

- Password and MFA standard: see **Passwords → Contoso Domain Admin (Azure AD)**
- Asset register: see **Configurations**
- Site access and hours: see **Locations → Contoso Manchester Works**

> Laptops are BitLocker-encrypted and Intune-managed. Never issue a local administrator
> account to a starter; request elevation through the service desk instead.
"""

DOC_BODIES["Vendor Escalation Matrix"] = """# Vendor Escalation Matrix — Fabrikam Health

**Owner:** Renee Duval (Practice Manager) · **Technical contact:** MSP service desk
**Review cadence:** quarterly, or when a contract or account manager changes

## 1. Why this exists

Clinical systems cannot wait for a generic support queue. This matrix tells the on-call
engineer exactly who to contact, in what order, and what response to expect — including the
contractual numbers we can quote when a vendor tries to downgrade a P1.

## 2. Vendor summary

| Vendor | Service | Account | P1 response | Contract |
| --- | --- | --- | --- | --- |
| HealthRecords Cloud | EHR SaaS platform | FH-HRC-88120 | 30 min, 24/7 | Renews in 58 days |
| Veeam Software | Backup licensing + support | FH-VEEM-88201 | 2 h, 24/7 | Renews in 40 days |
| QNAP | NAS hardware | FH-QNAP-4471 | Next business day | In warranty |
| Circuit provider | Primary fibre at Raleigh | FH-CIRC-2291 | 4 h on-site | 3-year term |
| Microsoft | Microsoft 365 tenant | CSP via MSP | 1 h, Sev A | CSP agreement |

## 3. Escalation paths

### 3.1 HealthRecords Cloud (clinical platform)

1. **L1:** Vendor support portal → ticket, category *Clinical availability*.
2. **L2:** Account manager (see the contract pack) — quote ticket number and patient impact.
3. **L3:** Vendor director of client services; loop in Renee Duval and Tomás Herrera.
4. **Internal:** If downtime exceeds 30 minutes, the MSP incident manager opens a bridge and
   notifies the practice managers at all three clinics.

> Any suspected PHI exposure must be reported to Tomás Herrera **within 1 hour** so the
> HIPAA breach assessment clock starts correctly.

### 3.2 Veeam (backup)

1. Open a case at the support portal with the job logs attached.
2. If the case is not acknowledged in 2 hours, call the published P1 number and quote the
   contract ID.
3. If backups are at risk for more than 24 hours, invoke the DR plan's Tier 1 process.

### 3.3 QNAP (NAS hardware)

1. Raise a ticket with the serial number and a photo of the fault LEDs.
2. Request advance replacement if a drive has failed twice in 30 days.
3. Log the RMA number against the NAS configuration record.

## 4. Internal escalation ladder

| Level | Who | When |
| --- | --- | --- |
| 1 | MSP service desk | Every ticket starts here |
| 2 | MSP on-call engineer | P1, or no response in 30 minutes |
| 3 | MSP incident manager | P1 longer than 60 minutes, or any PHI risk |
| 4 | Renee Duval / Tomás Herrera | Clinical or compliance impact |
| 5 | Vendor executive escalation | Contractual breach or repeated failure |

## 5. Ticket content template

```text
Impact:        <clinics / users / systems affected>
Start time:    <local time, ET>
Symptom:       <what users see>
Scope:         <one clinic / all clinics / one system>
Already tried: <steps taken, with timestamps>
Vendor ticket: <number, if any>
PHI involved:  <yes / no / unknown — if unknown, treat as yes>
```

## 6. Quarterly review checklist

- [ ] Confirm every vendor's account number and P1 phone number still work
- [ ] Check contract and warranty expiry dates against the vault
- [ ] Confirm named account managers have not changed
- [ ] Update this document and note the review date
- [ ] Test the after-hours number for the circuit provider
"""

DOC_BODIES["Wi-Fi & Guest Access"] = """# Wi-Fi & Guest Access — Fabrikam Health

**Sites:** Raleigh (flagship), Cary and Durham clinics · **Owner:** MSP network team
**Compliance note:** guest traffic must never reach the clinical VLAN (PHI segmentation)

## 1. SSIDs

| SSID | VLAN | Security | Who uses it | Notes |
| --- | --- | --- | --- | --- |
| FH-Staff | 30 | WPA2-Enterprise (RADIUS/NPS) | Clinical and admin staff | Certificate-based, no PSK |
| FH-Clinical-Devices | 30 | WPA2-Enterprise + MAC filter | Workstations on wheels, vitals monitors | Devices with no supplicant |
| FH-Guest | 40 | Captive portal, daily code | Patients and visitors | Client isolation, 4-hour sessions |
| FH-Printers | 35 | WPA2-PSK (rotated) | Legacy label printers | PSK in the vault |

## 2. RADIUS configuration

- NPS runs on **FH-DC01**. Clients are the two AP controllers per site.
- Staff authenticate with their Entra ID account via RADIUS extension.
- The certificate for PEAP is issued by the internal CA and must be trusted by Intune.
- Accounting records are kept for 90 days for audit purposes.

## 3. Guest access

1. The guest portal is hosted on the firewall's guest controller.
2. Visitors receive a daily code from reception; codes expire at midnight.
3. Bandwidth is limited to 5 Mbps per device; streaming and VPN protocols are blocked.
4. Guest traffic is isolated and may only reach the internet.
5. Access to the clinical VLAN is denied by an explicit rule — never rely on the portal alone.

## 4. PSK rotation (printers and legacy devices)

- [ ] Generate a new 24-character key in the vault
- [ ] Update the SSID profile on the controller at each site
- [ ] Re-provision the printers during a maintenance window (20:00–22:00 ET)
- [ ] Confirm the old key no longer associates
- [ ] Update the password record and note the rotation date

## 5. Troubleshooting

| Symptom | Check | Fix |
| --- | --- | --- |
| Staff laptop will not join | Certificate expiry, NPS log | Re-enrol the device in Intune |
| Guest portal loops | Clock skew on the controller | Sync NTP, retry |
| Slow clinical Wi-Fi | Channel utilisation, roaming | Move to 5 GHz, adjust power |
| Printer drops every morning | DHCP lease expiry | Reserve the address |

## 6. Security rules

- **Never** connect a guest device to the clinical VLAN, even temporarily.
- MAC filtering is a convenience, not a security control.
- Any new SSID requires a change request and a segmentation review.
- Guest network changes are logged against *Fabrikam Clinical VLAN 30* in the vault.

## 7. Review checklist

- [ ] Confirm guest isolation is still enforced after firmware updates
- [ ] Rotate the printer PSK on schedule
- [ ] Review RADIUS accounting for unknown devices
- [ ] Check that all APs are on supported firmware
- [ ] Verify the clinical VLAN cannot reach the guest subnet in either direction
"""

# ---------------------------------------------------------------------------
# checklists
# ---------------------------------------------------------------------------
CHECKLISTS: dict[str, list[dict]] = {
    "northwind-traders": [
        {
            "name": "New Starter Day-One IT Checklist",
            "description": "Reception and warehouse starters, completed by the service desk.",
            "steps": [
                {
                    "label": "Create the AD account and assign the M365 Business Premium licence",
                    "done": True,
                },
                {
                    "label": "Add to the correct security groups (never copy an existing user)",
                    "done": True,
                },
                {"label": "Image the workstation and join it to the domain", "done": True},
                {"label": "Map the department share and the label printer", "done": False},
                {
                    "label": "Enrol MFA and hand over the temporary password in person",
                    "done": False,
                },
                {
                    "label": "Walk through the acceptable-use policy and get it signed",
                    "done": False,
                },
                {
                    "label": "Record the asset serial number against the starter's name",
                    "done": False,
                },
            ],
            "tags": ["onboarding", "checklist", "service-desk"],
            "_created_days": 300,
            "_updated_days": 11,
        },
    ],
    "contoso-ltd": [
        {
            "name": "Quarterly Firewall & Patch Review",
            "description": "Run every quarter before the client security review with Oliver Grant.",
            "steps": [
                {
                    "label": "Export the Sophos config and diff it against the vault copy",
                    "done": True,
                },
                {
                    "label": "Confirm firmware is current on the firewall and both switches",
                    "done": True,
                },
                {"label": "Review admin accounts and MFA enrolment", "done": True},
                {"label": "Check failed-login alerts for the last 90 days", "done": False},
                {"label": "Confirm Windows and ERP patches applied on CT-SQL01", "done": False},
                {"label": "Verify the Veeam job success rate is above 95%", "done": False},
                {"label": "Update the Firewall Rules Summary document", "done": False},
            ],
            "tags": ["security", "quarterly", "review"],
            "_created_days": 220,
            "_updated_days": 12,
        },
    ],
}

# ---------------------------------------------------------------------------
# attachments: real bytes, metadata matches the file exactly
# ---------------------------------------------------------------------------
README_TXT = """NORTHWIND TRADERS — IT HANDOVER NOTES
=====================================

Prepared by: MSP service delivery
Site:       4820 Marine Drive, Bellingham WA 98225
Contact:    Dana Whitmore (IT Manager) — dana.whitmore@northwindtraders.com

WHAT IS IN THIS FOLDER
----------------------
1. northwind-inventory.csv ....... asset export taken from the configuration register
2. northwind-network.png ......... (not included in this archive) cabinet photo reference
3. Firewall and backup runbooks ... see the Documents collection in the vault

DAILY CHECKS
------------
- Backup jobs on NW-DC02: BKP-NW-DC01 (23:00) and BKP-NW-FS01 (23:30).
  A failed job must be raised with the service desk before 09:00 the next day.
- NAS NW-FS01 volume health (alert below 85%).
- FortiGate UTM definitions update automatically; confirm weekly.

KNOWN ISSUES
------------
- NW-DC01 hardware warranty expired. Replacement approved in the FY26 plan.
- NW-WS-RECEPTION is out of warranty; replacement approved.
- The mail relay certificate expired. New certificate requires DNS-01 validation
  because inbound port 80 is blocked at the edge.

CREDENTIALS
-----------
All credentials live in the vault. Domain and firewall admin accounts require MFA.
Never store passwords in this folder, in email or in Teams.

CHANGE CONTROL
--------------
Standard changes: service desk can approve.
Normal changes: Dana Whitmore approves in writing.
Emergency changes: MSP on-call lead may proceed, documentation within 24 hours.

Last updated: this quarter.
"""

VPN_NOTE_MD = """# Change Note — Contoso VPN Portal Certificate

**Change ref:** CHG-2026-0142
**Window:** 20:00–21:30 (Europe/London), outside production hours
**Engineer:** MSP network team
**Approved by:** Aisha Khan

## Summary

Replace the expiring certificate on `vpn.contoso.co.uk` (Sophos XGS 2100 SSL VPN portal)
and confirm that remote users can still authenticate with MFA.

## Steps performed

1. Generated the CSR on the firewall and submitted it to Sectigo.
2. Validated domain control with the DNS TXT record under `_dnsauth.vpn`.
3. Imported the issued certificate and the intermediate chain.
4. Bound the new certificate to the SSL VPN portal.
5. Restarted the VPN service and confirmed the portal presented the new certificate.

## Verification

| Check | Result |
| --- | --- |
| Portal loads over HTTPS | Pass |
| Certificate chain complete | Pass |
| MFA prompt still triggered | Pass |
| Test user (aisha.khan) signed in | Pass |
| Old certificate removed from the store | Pass |

## Rollback

The previous certificate and key are exported to the encrypted config backup
`CT-FW01_config_pre_CHG-2026-0142`. Re-import and rebind in under ten minutes if
users report failures.

## Follow-up

- [ ] Update the SSL certificate record with the new expiry date
- [ ] Ask Aisha to confirm the mobile clients reconnect
- [ ] Add the renewal reminder 30 days before expiry
"""

CSV_HEADER = [
    "name",
    "type",
    "model",
    "serial_number",
    "primary_ip",
    "operating_system",
    "warranty_expires_at",
]


def inventory_csv(configs: list[dict]) -> str:
    import csv
    import io as _io

    buffer = _io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for cfg in configs:
        writer.writerow(
            [
                cfg.get("name", ""),
                cfg.get("configuration_type", ""),
                cfg.get("model", ""),
                cfg.get("serial_number", ""),
                cfg.get("primary_ip", ""),
                cfg.get("operating_system", ""),
                cfg.get("warranty_expires_at", ""),
            ]
        )
    return buffer.getvalue()


def build_attachments(org_configs: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Attachment specs; bytes are produced in seed() so CSV can use real records."""
    return {
        "northwind-traders": [
            {
                "name": "northwind-readme.txt",
                "filename": "northwind-readme.txt",
                "description": "Handover notes for the Northwind service desk: daily checks, known issues and change control.",
                "tags": ["handover", "readme", "onboarding"],
                "mime_type": "text/plain",
                "bytes": README_TXT.encode("utf-8"),
                "related_ids": rel("documents", "Client Onboarding Runbook")
                + rel("configurations", "NW-DC01", "NW-DC02"),
                "_created_days": 330,
                "_updated_days": 60,
            },
            {
                "name": "northwind-inventory.csv",
                "filename": "northwind-inventory.csv",
                "description": "Asset inventory export (CSV) generated from the configuration register.",
                "tags": ["inventory", "csv", "export"],
                "mime_type": "text/csv",
                "bytes": inventory_csv(org_configs["northwind-traders"]).encode("utf-8"),
                "related_ids": rel(
                    "configurations", *[c["name"] for c in org_configs["northwind-traders"]]
                ),
                "_created_days": 120,
                "_updated_days": 6,
            },
        ],
        "contoso-ltd": [
            {
                "name": "contoso-vpn-certificate-change.md",
                "filename": "contoso-vpn-certificate-change.md",
                "description": "Change note and verification evidence for the SSL VPN certificate replacement.",
                "tags": ["change", "certificate", "vpn"],
                "mime_type": "text/markdown",
                "bytes": VPN_NOTE_MD.encode("utf-8"),
                "related_ids": rel("domains", "contoso.co.uk") + rel("configurations", "CT-FW01"),
                "_created_days": 60,
                "_updated_days": 3,
            },
        ],
        "fabrikam-health": [
            {
                "name": "fabrikam-network-diagram.png",
                "filename": "fabrikam-network-diagram.png",
                "description": "Simplified network diagram for the Raleigh clinic: WAN, firewall, core switch, servers and guest Wi-Fi.",
                "tags": ["network", "diagram", "png"],
                "mime_type": "image/png",
                "bytes": network_diagram_png(),
                "related_ids": rel("networks", "Fabrikam Clinical VLAN 30")
                + rel("configurations", "FH-DC01", "FH-NAS-BACKUP"),
                "_created_days": 90,
                "_updated_days": 14,
            },
        ],
    }


# ---------------------------------------------------------------------------
# seeding
# ---------------------------------------------------------------------------
# IPAM (subnets + address rows)
# ---------------------------------------------------------------------------
#: One subnet per organization, matching the Networks records above, with the
#: addresses that already show up as ``primary_ip`` on configurations marked as
#: in use. Built from the seeded configurations rather than hard-coded, so the
#: IPAM grid and the records can never disagree.
IPAM_SUBNETS: dict[str, dict] = {
    "northwind-traders": {
        "network": "10.10.1.0/24",
        "name": "Northwind HQ LAN",
        "vlan": "10",
        "gateway": "10.10.1.1",
        "dns": "10.10.1.10, 10.10.1.11",
        "description": "Staff LAN at Bellingham HQ; DHCP and DNS on NW-DC01.",
    },
    "contoso-ltd": {
        "network": "10.20.5.0/24",
        "name": "Contoso Works LAN",
        "vlan": "5",
        "gateway": "10.20.5.1",
        "dns": "10.20.5.10",
        "description": "Office and production LAN.",
    },
    "fabrikam-health": {
        "network": "10.30.2.0/24",
        "name": "Fabrikam Clinical VLAN 30",
        "vlan": "30",
        "gateway": "10.30.2.1",
        "dns": "10.30.2.10",
        "description": "Clinical workstation and records-server segment (PHI).",
    },
}

#: Addresses that should be occupied even though no configuration claims them,
#: e.g. infrastructure handed out by DHCP. status, hostname, description.
IPAM_EXTRA_HOSTS: dict[str, list[tuple[str, str, str, str]]] = {
    "northwind-traders": [
        ("10.10.1.100", "reserved", "NW-DHCP-POOL", "Start of the DHCP pool (10.10.1.100–199)"),
        ("10.10.1.199", "reserved", "NW-DHCP-POOL", "End of the DHCP pool"),
        ("10.10.1.30", "static", "NW-PRN-SHIPPING", "Shipping label printer, DHCP reservation"),
    ],
    "contoso-ltd": [
        ("10.20.5.100", "reserved", "CT-DHCP-POOL", "Start of the DHCP pool (10.20.5.100–220)"),
        ("10.20.5.40", "static", "CT-SW-CORE", "Core switch management address"),
    ],
    "fabrikam-health": [
        ("10.30.2.50", "reserved", "FH-DHCP-POOL", "Start of the DHCP pool (10.30.2.50–200)"),
        ("10.30.2.60", "static", "FH-NURSE-STATION", "WOW cart, clinical VLAN only"),
    ],
}


def seed_ipam(store: Store, counts: dict[str, dict[str, int]]) -> None:
    """Give every organization one populated subnet.

    Uses the real ``Ipam`` class so the on-disk shape is exactly what the app
    writes at runtime. Addresses come from the configurations that already exist
    in this organization, plus a few infrastructure rows.
    """
    from app.ipam import Ipam

    ip = Ipam(store)
    for org_id, spec in IPAM_SUBNETS.items():
        try:
            subnet = ip.create_subnet(org_id, spec["network"],
                                      name=spec["name"], vlan=spec["vlan"],
                                      gateway=spec["gateway"], dns=spec["dns"],
                                      description=spec["description"],
                                      actor=ADMIN)
        except Exception as exc:      # a re-run without --reset
            print(f"  skipped IPAM for {org_id}: {exc}")
            continue

        subnet_id = subnet["id"]

        # One row per configuration that has an address inside this subnet.
        for cfg in store.list_records(org_id, "configurations"):
            address = str(cfg.get("primary_ip") or "").strip()
            if not address or not address.startswith(spec["network"].split("/")[0][:6]):
                continue
            ctype = str(cfg.get("configuration_type") or "")
            status = {
                "Server": "device",
                "Firewall": "gateway" if address == spec["gateway"] else "device",
                "Router": "device",
                "Switch": "device",
                "NAS": "static",
                "Workstation": "device",
                "Printer": "static",
                "VM": "vm",
                "Cloud Service": "reserved",
                "Application": "reserved",
            }.get(ctype, "device")
            ip.update_host(org_id, subnet_id, address, {
                "status": status,
                "hostname": cfg.get("hostname") or cfg.get("name", ""),
                "description": cfg.get("name", ""),
                "mac": cfg.get("mac_address", ""),
                "model": cfg.get("model", ""),
                "configuration_id": cfg["id"],
            }, actor=ADMIN)

        for address, status, hostname, description in IPAM_EXTRA_HOSTS.get(org_id, []):
            ip.update_host(org_id, subnet_id, address, {
                "status": status, "hostname": hostname, "description": description,
            }, actor=ADMIN)

        # Pretend a scan ran last week so the dashboard sorts sensibly.
        # update_subnet() only accepts the editable fields, so stamp the scan
        # time on disk directly — that is what apply_scan() would write.
        from app.ipam import subnet_dir as _subnet_dir

        meta_path = _subnet_dir(store, org_id) / f"{subnet_id}.json"
        meta = read_json(meta_path, {}) or {}
        meta["last_scan_at"] = iso(utcnow() - timedelta(days=7))
        write_json(meta_path, meta)
        counts.setdefault(spec.get("name") or org_id, {})["subnets"] = 1


# ---------------------------------------------------------------------------


def restamp_activity(store, span_days: int = 330) -> int:
    """Spread the seeded activity feed back over the past year.

    log_activity() stamps entries with the current time as it writes, which makes
    the demo feed read "just now" for every line. Rewrite the file afterwards so
    events step backwards from now, newest last (the order the app expects).
    """
    path = store.root / "activity.jsonl"
    if not path.exists():
        return 0
    raw = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    entries = []
    for line in raw:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    total = len(entries)
    if not total:
        return 0

    # Oldest event is span_days ago, newest a few minutes ago.
    now = utcnow()
    step = (span_days * 86400) / max(total - 1, 1)
    for index, entry in enumerate(entries):
        # jitter so events do not land on a perfectly even grid
        wobble = RNG.uniform(-0.35, 0.35) * step
        offset = (total - 1 - index) * step + wobble
        stamp = now - timedelta(seconds=max(offset, 60))
        entry["at"] = iso(stamp)
    with open(path, "w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return total


def seed(store: Store) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}

    # Organizations first — save_org() also creates every collection folder.
    for spec in ORGS:
        created_at, updated_at = _stamp(
            spec.get("_created_days", 300), spec.get("_updated_days", 20)
        )
        meta = {
            "id": spec["id"],
            "name": spec["name"],
            "description": spec.get("description", ""),
            "url": spec.get("url", ""),
            "phone_number": spec.get("phone_number", ""),
            "address_1": spec.get("address_1", ""),
            "address_2": spec.get("address_2", ""),
            "city": spec.get("city", ""),
            "region": spec.get("region", ""),
            "postal_code": spec.get("postal_code", ""),
            "country": spec.get("country", ""),
            "tags": list(spec.get("tags") or []),
            "created_at": created_at,
            "updated_at": updated_at,
            "created_by": ADMIN,
            "updated_by": ADMIN,
        }
        store.save_org(meta)
        store.log_activity(ADMIN, "create", "organizations", spec["id"], spec["id"], spec["name"])

    # Global flexible asset types.
    for spec in FLEXIBLE_ASSET_TYPES:
        spec = dict(spec)
        created_days = spec.pop("_created_days", 300)
        updated_days = spec.pop("_updated_days", 40)
        created_at, updated_at = _stamp(created_days, updated_days)
        spec["created_at"] = created_at
        spec["updated_at"] = updated_at
        store.save_fatype(spec)
        # save_fatype stamps updated_at itself; put the demo timestamps back.
        path = store.root / "flexible_asset_types" / f"{spec['id']}.json"
        saved = read_json(path, {}) or {}
        saved["created_at"] = created_at
        saved["updated_at"] = updated_at
        write_json(path, saved)

    # Everything else, organisation by organisation.
    for spec in ORGS:
        org_id = spec["id"]
        for collection in (
            "locations",
            "contacts",
            "configurations",
            "passwords",
            "domains",
            "ssl_certificates",
            "flexible_assets",
            "networks",
            "vendors",
            "websites",
            "checklists",
            "documents",
        ):
            source = {
                "locations": LOCATIONS,
                "contacts": CONTACTS,
                "configurations": CONFIGURATIONS,
                "passwords": PASSWORDS,
                "domains": DOMAINS,
                "ssl_certificates": SSL_CERTS,
                "flexible_assets": FLEXIBLE_ASSETS,
                "networks": NETWORKS,
                "vendors": VENDORS,
                "websites": WEBSITES,
                "checklists": CHECKLISTS,
                "documents": DOCUMENTS,
            }[collection]
            for item in source.get(org_id, []):
                data = dict(item)
                data.setdefault("id", rid(collection, data["name"]))
                record = create(store, org_id, collection, data)
                if collection == "documents":
                    body = DOC_BODIES.get(data["name"], "")
                    store.write_doc_body(org_id, record["id"], body)

        # Attachments: create metadata, write the exact bytes, then record size/mime.
        configs_for_org = store.list_records(org_id, "configurations")
        for spec_att in build_attachments(
            {
                "northwind-traders": configs_for_org,
                "contoso-ltd": configs_for_org,
                "fabrikam-health": configs_for_org,
            }
        ).get(org_id, []):
            payload = dict(spec_att)
            blob = payload.pop("bytes")
            mime = payload.pop("mime_type", None) or (
                mimetypes.guess_type(payload["filename"])[0] or "application/octet-stream"
            )
            payload.setdefault("id", rid("attachments", payload["filename"]))
            payload.pop("size", None)
            payload.pop("stored_name", None)
            payload.pop("extension", None)
            record = create(store, org_id, "attachments", payload)
            stored_name = store.store_attachment_bytes(
                org_id, record["id"], payload["filename"], blob
            )
            extension = (
                "." + payload["filename"].rsplit(".", 1)[1].lower()
                if "." in payload["filename"]
                else ""
            )
            store.update_record(
                org_id,
                "attachments",
                record["id"],
                {
                    "filename": payload["filename"],
                    "stored_name": stored_name,
                    "size": len(blob),
                    "mime_type": mime,
                    "extension": extension,
                },
                actor=ADMIN,
            )

    seed_ipam(store, counts)

    # Racks come after IPAM: a rack references configurations, and the network
    # sync wants the subnets to exist first so VLAN labels resolve.
    try:
        from seed_racks import seed_racks as _seed_racks

        _seed_racks(store, counts)
    except Exception as exc:              # a demo fixture must never break seeding
        print(f"  skipped racks: {exc}")

    # Derive every network <-> IPAM <-> configuration cross-reference.
    from app.netsync import resync_org

    for spec in ORGS:
        try:
            resync_org(store, spec["id"], ADMIN)
        except Exception as exc:
            print(f"  skipped network sync for {spec['id']}: {exc}")

    apply_timestamps(store)

    # Per-org counts for the summary.
    for spec in ORGS:
        org_id = spec["id"]
        counts[spec["name"]] = {c: len(store.list_records(org_id, c)) for c in ORG_COLLECTIONS}
    return counts


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def reset_data_dir(root: Path) -> None:
    if root.resolve() in {Path("/"), Path.home().resolve()}:
        raise SystemExit(f"Refusing to wipe {root} — pick a dedicated data directory.")
    if root.exists():
        for child in root.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    root.mkdir(parents=True, exist_ok=True)


def verify(store: Store) -> bool:
    """Cheap post-seed sanity checks: doc bodies on disk and real attachment bytes."""
    ok = True
    for org in store.list_orgs():
        org_id = org["id"]
        docs = store.list_records(org_id, "documents")
        bodies = 0
        for doc in docs:
            body = store.read_doc_body(org_id, doc["id"])
            body_path = store.doc_body_path(org_id, doc["id"])
            if body_path.exists() and len(body) > 200:
                bodies += 1
            else:
                ok = False
                print(f"  ! document without a body: {org_id}/{doc['id']}")
        print(f"  {org['name']}: {bodies}/{len(docs)} document bodies on disk")

        for att in store.list_records(org_id, "attachments"):
            path = store.attachment_file_path(org_id, att)
            if not path:
                ok = False
                print(f"  ! attachment file missing: {org_id}/{att['id']}")
                continue
            data = path.read_bytes()
            if len(data) != int(att.get("size") or -1):
                ok = False
                print(f"  ! attachment size mismatch: {att['filename']}")
            magic = path.suffix.lower() == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n")
            note = " PNG magic ok" if magic else ""
            print(f"  file {att['filename']}: {len(data)} bytes{note}")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Seed the vault with a realistic MSP demo dataset."
    )
    parser.add_argument(
        "--reset", action="store_true", help="delete everything inside the data directory first"
    )
    parser.add_argument(
        "--data",
        default=str(DEFAULT_DATA_DIR),
        metavar="DIR",
        help=f"data directory to seed (default: {DEFAULT_DATA_DIR})",
    )
    args = parser.parse_args(argv)

    data_dir = Path(args.data).expanduser().resolve()
    if args.reset:
        reset_data_dir(data_dir)

    store = Store(data_dir)
    store.bootstrap()

    if store.list_orgs():
        print(f"Data directory {data_dir} already contains organizations.")
        print("Re-run with --reset to rebuild the demo vault from scratch.")
        return 1

    print(f"Seeding demo vault into {data_dir}")
    counts = seed(store)
    restamp_activity(store)

    # Rebuild the global search index last so it covers everything.
    index = store.build_index()

    print("\nRecords per collection")
    print("-" * 58)
    collections = list(ORG_COLLECTIONS)
    totals = {c: 0 for c in collections}
    header = (
        f"{'collection':<20}" + "".join(f"{o['name'][:11]:>13}" for o in ORGS) + f"{'total':>8}"
    )
    print(header)
    for collection in collections:
        row = f"{collection:<20}"
        total = 0
        for org in ORGS:
            count = counts[org["name"]].get(collection, 0)
            total += count
            row += f"{count:>13}"
        totals[collection] = total
        print(row + f"{total:>8}")
    print("-" * 58)
    print(f"{'organizations':<20}{len(ORGS):>13}{'':>13}{'':>13}{len(ORGS):>8}")
    print(
        f"{'flexible_asset_types':<20}{len(FLEXIBLE_ASSET_TYPES):>13}{'':>13}{'':>13}"
        f"{len(FLEXIBLE_ASSET_TYPES):>8}"
    )
    print(
        f"\nSearch index entries: {index['count']}  ·  activity events: "
        f"{len(store.activity(limit=100000))}"
    )

    print("\nVerification")
    print("-" * 58)
    ok = verify(store)
    print("-" * 58)
    print("Seed complete." if ok else "Seed finished WITH WARNINGS — see above.")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
