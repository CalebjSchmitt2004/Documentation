"""Which collections an organization actually uses.

A vault that only does network documentation should not be asked about racks and
checklists every time somebody opens the sidebar. This module decides what is
*on* for an organization, from two layers:

1. a global default set in **Settings → Modules**, and
2. an optional per-organization override on the organization record
   (``organization.modules``).

The override only ever has to name the things that differ. A collection absent
from both layers is enabled, so upgrading an existing vault turns nothing off
by accident — the safe direction for a documentation tool.
"""

from __future__ import annotations

from typing import Any

#: Collections a vault may reasonably not want. Order is the order they are
#: shown in the settings panel: the assets people are most likely to skip first.
OPTIONAL_MODULES: list[dict[str, str]] = [
    {
        "collection": "racks",
        "label": "Racks",
        "icon": "server",
        "blurb": "Physical rack elevations with devices, ports and cables.",
    },
    {
        "collection": "checklists",
        "label": "Checklists",
        "icon": "check-square",
        "blurb": "Repeatable procedures with tickable steps.",
    },
    {
        "collection": "networks",
        "label": "Networks",
        "icon": "network",
        "blurb": "Subnets, VLANs, gateways and DHCP notes.",
    },
    {
        "collection": "flexible_assets",
        "label": "Flexible Assets",
        "icon": "layers",
        "blurb": "Your own asset types: vendors, contracts, licences.",
    },
    {
        "collection": "domains",
        "label": "Domain Tracker",
        "icon": "globe",
        "blurb": "Registrars, expiry dates and DNS ownership.",
    },
    {
        "collection": "ssl_certificates",
        "label": "SSL Tracker",
        "icon": "shield",
        "blurb": "Certificate inventory with issuer and expiry tracking.",
    },
    {
        "collection": "vendors",
        "label": "Vendors",
        "icon": "truck",
        "blurb": "Suppliers and service providers with account numbers.",
    },
    {
        "collection": "websites",
        "label": "Websites",
        "icon": "monitor",
        "blurb": "Hosted sites, CMS logins and hosting providers.",
    },
    {
        "collection": "locations",
        "label": "Locations",
        "icon": "map-pin",
        "blurb": "Sites and addresses, with time zones and network notes.",
    },
    {
        "collection": "contacts",
        "label": "Contacts",
        "icon": "users",
        "blurb": "The people at your clients, with roles and contact details.",
    },
    {
        "collection": "documents",
        "label": "Documents",
        "icon": "file-text",
        "blurb": "Markdown documents in folders, versioned on every save.",
    },
    {
        "collection": "attachments",
        "label": "Files",
        "icon": "paperclip",
        "blurb": "Installers, exports, screenshots — stored byte-for-byte.",
    },
    {
        "collection": "passwords",
        "label": "Passwords",
        "icon": "key",
        "blurb": "The credential vault: logins, OTP, notes and folders.",
    },
]

MODULE_COLLECTIONS = tuple(m["collection"] for m in OPTIONAL_MODULES)
MODULE_BY_COLLECTION = {m["collection"]: m for m in OPTIONAL_MODULES}

#: Collections that are always available. Removing these would leave a vault
#: with nothing to document, so they are deliberately not switchable.
ALWAYS_ON = ("configurations", "organizations")


def _truthy(value: Any) -> bool | None:
    """``None`` means "not specified", which is different from False."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


def defaults(settings) -> dict[str, bool]:
    """The global switch for each optional collection.

    Anything not stored is on: an existing vault must never silently lose a
    section because a settings key was added later.
    """
    stored = {}
    try:
        stored = settings.modules() or {}
    except Exception:
        stored = {}
    out: dict[str, bool] = {}
    for collection in MODULE_COLLECTIONS:
        value = _truthy(stored.get(collection))
        out[collection] = True if value is None else value
    return out


def effective(settings, org: dict | None) -> dict[str, bool]:
    """Global defaults, then the organization's own overrides."""
    out = defaults(settings)
    if org:
        overrides = org.get("modules") or {}
        if isinstance(overrides, dict):
            for collection in MODULE_COLLECTIONS:
                value = _truthy(overrides.get(collection))
                if value is not None:
                    out[collection] = value
    return out


def enabled(settings, org: dict | None, collection: str) -> bool:
    if collection in ALWAYS_ON:
        return True
    if collection not in MODULE_COLLECTIONS:
        return True
    return effective(settings, org).get(collection, True)


def group_for(collections: dict[str, Any], flags: dict[str, bool]) -> list[dict]:
    """Filter SIDEBAR_GROUPS-shaped data down to what is switched on."""
    groups = []
    for group in collections:
        entries = [e for e in group["entries"] if flags.get(e["collection"], True)]
        if entries:
            groups.append({**group, "entries": entries})
    return groups


def overrides_for(org: dict | None) -> dict[str, bool]:
    """Only the per-org values that were explicitly set (for the org form)."""
    out: dict[str, bool] = {}
    if org:
        raw = org.get("modules") or {}
        if isinstance(raw, dict):
            for collection in MODULE_COLLECTIONS:
                value = _truthy(raw.get(collection))
                if value is not None:
                    out[collection] = value
    return out
