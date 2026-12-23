"""Upstream API compatibility.

IT Glue's public API (https://api.itglue.com/developer/) is JSON:API with
**kebab-case** attribute names (``organization-id``, ``configuration-type-name``,
``warranty-expires-at``) and **numeric** ids. This module lets the clone speak
that dialect as well as its own native snake_case one, so an existing IT Glue
script has a fighting chance of working against a self-hosted vault.

Two things happen here:

* :func:`kebab_to_snake` / :func:`snake_to_kebab` translate attribute names.
* :func:`serialize_itglue` emits a record in IT Glue's envelope, including the
  relationship/sideload shape it uses.

Resource names follow IT Glue's own list (organizations, configurations,
passwords, flexible-asset-types, flexible-assets, documents, contacts,
locations, domains, checklists, document-folders, password-folders,
configuration-types, configuration-statuses, related-items, ...).
"""

from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------------------
# name translation
# ---------------------------------------------------------------------------
_KEBAB = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")


def kebab_to_snake(name: str) -> str:
    return name.replace("-", "_")


def snake_to_kebab(name: str) -> str:
    return name.replace("_", "-")


def looks_kebab(name: str) -> bool:
    return bool(_KEBAB.match(name))


# Native field -> IT Glue attribute name, for the fields we model.
UPSTREAM_ATTRIBUTE_MAP: dict[str, str] = {
    # shared
    "name": "name",
    "description": "description",
    "notes": "notes",
    "tags": "tags",
    "related_ids": "related-items",
    "created_at": "created-at",
    "updated_at": "updated-at",
    "created_by": "created-by",
    "updated_by": "updated-by",
    "organization_id": "organization-id",
    "archived": "archived",
    # organizations
    "url": "url",
    "phone_number": "phone",
    "address_1": "address-1",
    "address_2": "address-2",
    "city": "city",
    "region": "region",
    "postal_code": "postal-code",
    "country": "country",
    "short_name": "short-name",
    # configurations (IT Glue vocabulary)
    "configuration_type": "configuration-type-name",
    "model": "model-name",
    "serial_number": "serial-number",
    "operating_system": "operating-system-name",
    "primary_ip": "primary-ip",
    "mac_address": "mac-address",
    "asset_tag": "asset-tag",
    "installed_by": "installed-by",
    "purchased_by": "purchased-by",
    "installed_at": "installed-at",
    "purchased_at": "purchased-at",
    "warranty_expires_at": "warranty-expires-at",
    "operating_system_notes": "operating-system-notes",
    "default_gateway": "default-gateway",
    "position": "position",
    "restricted": "restricted",
    "quick_notes": "quick-notes",
    "alert": "alert",
    "important": "important",
    "hostname": "hostname",
    "cpu": "cpu",
    "ram": "ram",
    "storage": "storage",
    "firmware": "firmware",
    "licence_key": "licence-key",
    "licence_expires_at": "licence-expires-at",
    # passwords
    "username": "username",
    "password": "password",
    "otp_secret": "otp-secret",
    "password_url": "url",
    "password_folder": "password-folder-name",
    "password_notes": "notes",
    "password_updated_at": "password-updated-at",
    "autofill_selectors": "autofill-selectors",
    "shareable": "shareable",
    "is_live": "is-live",
    "generated_password_type": "generated-password-type",
    # contacts
    "title": "title",
    "email": "contact-emails",
    "phone": "contact-phones",
    "mobile": "mobile",
    "department": "department",
    "location_id": "location-id",
    "is_primary": "primary",
    # locations
    "time_zone": "time-zone",
    # domains
    "registrar": "registrar",
    "registered_at": "registered-at",
    "expires_at": "expiration-date",
    "dns_provider": "dns-provider",
    "auto_renew": "auto-renew",
    "nameservers": "nameservers",
    # ssl
    "common_name": "common-name",
    "issuer": "issuer",
    "valid_from": "valid-from",
    "valid_to": "valid-to",
    "san": "san",
    # documents
    "folder": "document-folder-name",
    "document_folder_id": "document-folder-id",
    "body_markdown": "content",
    "public": "public",
    "is_uploaded": "is-uploaded",
    "published_at": "published-at",
    "published_by": "published-by",
    # flexible assets
    "flexible_asset_type_id": "flexible-asset-type-id",
    "flexible_asset_type_name": "flexible-asset-type",
    # attachments
    "filename": "attachment-file-name",
    "mime_type": "attachment-content-type",
    "size": "attachment-file-size",
    "stored_name": "download-url",
}

# Reverse map, tolerant of the same IT Glue name mapping to several natives
# (e.g. ``url`` is used by websites and passwords).
UPSTREAM_REVERSE_MAP: dict[str, str] = {}
for _native, _itg in UPSTREAM_ATTRIBUTE_MAP.items():
    UPSTREAM_REVERSE_MAP.setdefault(_itg, _native)


def to_itglue_attributes(record: dict[str, Any], resource: str) -> dict[str, Any]:
    """Rename a native record's keys to IT Glue's attribute names."""
    out: dict[str, Any] = {}
    for key, value in record.items():
        if key.startswith("_") or key in {"id", "organization_id"}:
            continue
        out[UPSTREAM_ATTRIBUTE_MAP.get(key, snake_to_kebab(key))] = value
    # IT Glue returns null rather than omitting empty attributes.
    return out


def from_itglue_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """Translate an incoming IT Glue attribute payload into native keys."""
    out: dict[str, Any] = {}
    for key, value in attrs.items():
        native = UPSTREAM_REVERSE_MAP.get(key)
        if native is None:
            native = kebab_to_snake(key) if looks_kebab(key) else key
        out[native] = value
    return out


# ---------------------------------------------------------------------------
# serialisation
# ---------------------------------------------------------------------------
def serialize_itglue(resource: str, record: dict[str, Any], base_url: str = "") -> dict[str, Any]:
    """One record in IT Glue's JSON:API envelope."""
    org_id = record.get("organization_id", "")
    resource_id = record.get("id", "")
    attrs = to_itglue_attributes(record, resource)
    attrs.setdefault("created-at", record.get("created_at"))
    attrs.setdefault("updated-at", record.get("updated_at"))
    attrs.setdefault("organization-id", org_id)

    payload: dict[str, Any] = {
        "id": str(resource_id),
        "type": resource,
        "attributes": attrs,
        "relationships": {},
        "links": {},
    }
    if org_id:
        payload["relationships"]["organization"] = {
            "data": {"type": "organizations", "id": str(org_id)}
        }
    if base_url:
        payload["links"]["self"] = f"{base_url}/api/v1/{resource}/{resource_id}"
    related = record.get("related_ids") or []
    if related:
        payload["relationships"]["related-items"] = {
            "data": [
                {"type": str(item).split(":", 1)[0], "id": str(item).split(":", 1)[-1]}
                for item in related
                if isinstance(item, str) and ":" in item
            ]
        }
    return payload


def document_envelope(
    resource: str, records: list[dict], *, page: int, size: int, total: int, base_url: str = ""
) -> dict[str, Any]:
    """Collection envelope with IT Glue's pagination meta keys."""
    last_page = max(1, (total + size - 1) // size)
    links = {
        "first": f"{base_url}/api/v1/{resource}?page[number]=1&page[size]={size}",
        "last": f"{base_url}/api/v1/{resource}?page[number]={last_page}&page[size]={size}",
    }
    if page > 1:
        links["prev"] = f"{base_url}/api/v1/{resource}?page[number]={page - 1}&page[size]={size}"
    if page < last_page:
        links["next"] = f"{base_url}/api/v1/{resource}?page[number]={page + 1}&page[size]={size}"
    return {
        "data": [serialize_itglue(resource, r, base_url) for r in records],
        "meta": {
            "current-page": page,
            "next-page": page + 1 if page < last_page else None,
            "prev-page": page - 1 if page > 1 else None,
            "total-pages": last_page,
            "total-count": total,
        },
        "links": links,
    }


# ---------------------------------------------------------------------------
# Regional API bases, as documented by IT Glue.
# ---------------------------------------------------------------------------
UPSTREAM_API_BASES = {
    "us": "https://api.itglue.com",
    "eu": "https://api.eu.itglue.com",
    "au": "https://api.au.itglue.com",
}


def migration_report() -> dict:
    """What an IT Glue export would look like against this vault's fields."""
    return {
        "regional_bases": UPSTREAM_API_BASES,
        "auth_header_upstream": "x-api-key",
        "content_type_upstream": "application/vnd.api+json",
        "pagination": {"page[number]": "1-based page", "page[size]": "max 1000"},
        "sorting": {"sort": "field", "descending": "-field", "multi": "comma separated"},
        "filtering": [
            "filter[field]",
            "filter[organization_id]",
            "filter[id]",
            "filter[created_at]=start,end",
        ],
        "sideloading": ["include=attachments", "include=passwords"],
        "bulk": "PATCH with a data[] array (not implemented here)",
    }


# ---------------------------------------------------------------------------
# the full IT Glue resource list, for the compatibility index
# ---------------------------------------------------------------------------
UPSTREAM_RESOURCES = [
    "attachments",
    "checklists",
    "configuration-interfaces",
    "configuration-statuses",
    "configuration-types",
    "configurations",
    "contact-types",
    "contacts",
    "countries",
    "document-folders",
    "document-images",
    "document-sections",
    "documents",
    "domains",
    "expirations",
    "exports",
    "flexible-asset-fields",
    "flexible-asset-types",
    "flexible-assets",
    "groups",
    "locations",
    "logs",
    "manufacturers",
    "models",
    "operating-systems",
    "organization-statuses",
    "organization-types",
    "organizations",
    "password-categories",
    "password-folders",
    "passwords",
    "platforms",
    "regions",
    "related-items",
    "resource-accesses",
    "user-metrics",
    "users",
]

# IT Glue's configuration-type catalogue, from the attribute names in its docs.
# Our Configuration Types align with these so an export maps 1:1 where it can.
UPSTREAM_CONFIGURATION_TYPES = [
    "Server",
    "Workstation",
    "Firewall",
    "Router",
    "Switch",
    "Access Point",
    "Printer",
    "NAS",
    "SAN",
    "VM",
    "Cloud Service",
    "Application",
    "Mobile Device",
    "UPS",
    "Other",
]

# The four document body shapes IT Glue advertises.
# They were never implemented in their API; this list is here so nobody looks
# for them and assumes we forgot. Real IT Glue returns plain strings.
UPSTREAM_UNIMPLEMENTED = {
    "structured document `sections`": "the endpoint exists but returns a string",
    "document `content`": "plain string in their API, not structured prose",
}

# Which of those this clone actually implements, and under which native name.
UPSTREAM_SUPPORTED = {
    "organizations": "organizations",
    "configurations": "configurations",
    "configuration-types": "configuration_types",
    "configuration-statuses": "configuration_statuses",
    "contacts": "contacts",
    "locations": "locations",
    "passwords": "passwords",
    "password-folders": "password_folders",
    "document-folders": "document_folders",
    "documents": "documents",
    "domains": "domains",
    "flexible-asset-types": "flexible_asset_types",
    "flexible-assets": "flexible_assets",
    "checklists": "checklists",
    "expirations": "expirations",
    "related-items": "related_items",
    "attachments": "attachments",
}
