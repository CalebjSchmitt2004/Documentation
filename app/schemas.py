"""Entity schemas.

Almost every screen is built from a field definition list: Configurations
have a *Configuration Type* with a field set, Flexible Assets have a *Flexible
Asset Type*. We do the same, so a single form renderer and a single table
renderer can serve every collection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class FieldDef:
    name: str  # storage key
    label: str
    kind: str = "text"  # text|textarea|markdown|select|number|date|datetime|
    # url|email|phone|password|bool|tags|multiselect
    options: list[str] = field(default_factory=list)
    required: bool = False
    placeholder: str = ""
    help: str = ""
    section: str = "General"
    width: str = "half"  # half|full|third
    in_table: bool = False
    secret: bool = False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "label": self.label,
            "kind": self.kind,
            "options": self.options,
            "required": self.required,
            "placeholder": self.placeholder,
            "help": self.help,
            "section": self.section,
            "width": self.width,
            "in_table": self.in_table,
            "secret": self.secret,
        }


# ---------------------------------------------------------------------------
# Collections and their friendly labels
# ---------------------------------------------------------------------------
COLLECTION_META: dict[str, dict[str, Any]] = {
    "configurations": {
        "label": "Configurations",
        "singular": "Configuration",
        "icon": "server",
        "route": "configurations",
        "title_field": "name",
        "number_prefix": "CFG",
        "blurb": "Every asset you support: servers, firewalls, workstations, applications.",
    },
    "contacts": {
        "label": "Contacts",
        "singular": "Contact",
        "icon": "users",
        "route": "contacts",
        "title_field": "name",
        "number_prefix": "CON",
        "blurb": "The people at your clients, with roles and contact details.",
    },
    "locations": {
        "label": "Locations",
        "singular": "Location",
        "icon": "map-pin",
        "route": "locations",
        "title_field": "name",
        "number_prefix": "LOC",
        "blurb": "Sites and addresses, with time zones and network notes.",
    },
    "passwords": {
        "label": "Passwords",
        "singular": "Password",
        "icon": "key",
        "route": "passwords",
        "title_field": "name",
        "number_prefix": "PWD",
        "blurb": "The credential vault: logins, OTP, notes and folders.",
    },
    "domains": {
        "label": "Domains",
        "singular": "Domain",
        "icon": "globe",
        "route": "domains",
        "title_field": "name",
        "number_prefix": "DOM",
        "blurb": "Registrars, expiry dates and DNS ownership.",
    },
    "ssl_certificates": {
        "label": "SSL Certificates",
        "singular": "SSL Certificate",
        "icon": "shield",
        "route": "ssl_certificates",
        "title_field": "common_name",
        "number_prefix": "SSL",
        "blurb": "Certificate inventory with issuer and expiry tracking.",
    },
    "flexible_assets": {
        "label": "Flexible Assets",
        "singular": "Flexible Asset",
        "icon": "layers",
        "route": "flexible_assets",
        "title_field": "name",
        "number_prefix": "FA",
        "blurb": "Your own asset types: vendors, contracts, licences, anything.",
    },
    "documents": {
        "label": "Documents",
        "singular": "Document",
        "icon": "file-text",
        "route": "documents",
        "title_field": "name",
        "number_prefix": "DOC",
        "blurb": "Markdown documents in folders, versioned on every save.",
    },
    "attachments": {
        "label": "Files",
        "singular": "File",
        "icon": "paperclip",
        "route": "attachments",
        "title_field": "filename",
        "number_prefix": "ATT",
        "blurb": "Installers, exports, screenshots — stored byte-for-byte.",
    },
    "networks": {
        "label": "Networks",
        "singular": "Network",
        "icon": "network",
        "route": "networks",
        "title_field": "name",
        "number_prefix": "NET",
        "blurb": "Subnets, VLANs, gateways and DHCP notes.",
    },
    "racks": {
        "label": "Racks",
        "singular": "Rack",
        "icon": "server",
        "route": "racks",
        "title_field": "name",
        "number_prefix": "RCK",
        "blurb": "Physical rack elevations with devices, ports and cables.",
    },
    "vendors": {
        "label": "Vendors",
        "singular": "Vendor",
        "icon": "truck",
        "route": "vendors",
        "title_field": "name",
        "number_prefix": "VEN",
        "blurb": "Suppliers and service providers with account numbers.",
    },
    "websites": {
        "label": "Websites",
        "singular": "Website",
        "icon": "monitor",
        "route": "websites",
        "title_field": "name",
        "number_prefix": "WEB",
        "blurb": "Hosted sites, CMS logins and hosting providers.",
    },
    "checklists": {
        "label": "Checklists",
        "singular": "Checklist",
        "icon": "check-square",
        "route": "checklists",
        "title_field": "name",
        "number_prefix": "CHK",
        "blurb": "Repeatable procedures with tickable steps.",
    },
}

DOCUMENT_FOLDERS = [
    "",
    "Onboarding",
    "Offboarding",
    "Procedures",
    "Network",
    "Security",
    "Disaster Recovery",
    "Projects",
    "Vendor Notes",
]

PASSWORD_FOLDERS = [
    "",
    "Domain",
    "Email",
    "Firewall",
    "Hypervisor",
    "Local Admin",
    "Network",
    "RMM",
    "Router",
    "Server",
    "Website",
    "Wi-Fi",
    "Other",
]

CONFIGURATION_TYPES: list[dict[str, Any]] = [
    {
        "name": "Server",
        "fields": [
            "model",
            "serial_number",
            "operating_system",
            "primary_ip",
            "cpu",
            "ram",
            "storage",
            "warranty_expires_at",
        ],
    },
    {
        "name": "Workstation",
        "fields": [
            "model",
            "serial_number",
            "operating_system",
            "primary_ip",
            "assigned_to",
            "warranty_expires_at",
        ],
    },
    {
        "name": "Firewall",
        "fields": ["model", "serial_number", "primary_ip", "firmware", "warranty_expires_at"],
    },
    {"name": "Router", "fields": ["model", "serial_number", "primary_ip", "firmware"]},
    {
        "name": "Switch",
        "fields": ["model", "serial_number", "primary_ip", "firmware", "port_count"],
    },
    {"name": "Access Point", "fields": ["model", "serial_number", "primary_ip", "firmware"]},
    {"name": "Printer", "fields": ["model", "serial_number", "primary_ip", "warranty_expires_at"]},
    {
        "name": "NAS",
        "fields": ["model", "serial_number", "primary_ip", "capacity_tb", "warranty_expires_at"],
    },
    {
        "name": "SAN",
        "fields": [
            "model",
            "serial_number",
            "primary_ip",
            "capacity_tb",
            "firmware",
            "warranty_expires_at",
        ],
    },
    {"name": "VM", "fields": ["operating_system", "primary_ip", "host", "cpu", "ram", "storage"]},
    {"name": "Cloud Service", "fields": ["url", "account_owner", "plan", "renewal_date"]},
    {"name": "Application", "fields": ["version", "vendor", "licence_key", "licence_expires_at"]},
    {
        "name": "Mobile Device",
        "fields": ["model", "serial_number", "operating_system", "assigned_to", "phone_number"],
    },
    {"name": "UPS", "fields": ["model", "serial_number", "capacity_tb", "warranty_expires_at"]},
    {"name": "Other", "fields": ["model", "serial_number"]},
]

# Field catalogue keyed by field name; Configuration Types pick from these and
# Flexible Asset Types get the same renderer with their own definitions.
FIELD_CATALOGUE: dict[str, FieldDef] = {
    # shared
    "name": FieldDef("name", "Name", "text", required=True, in_table=True),
    "description": FieldDef("description", "Description", "textarea", width="full"),
    "notes": FieldDef(
        "notes",
        "Notes",
        "markdown",
        width="full",
        placeholder="Supports Markdown. Annotations, quirks, history…",
    ),
    "tags": FieldDef("tags", "Tags", "tags", width="full"),
    "related_ids": FieldDef("related_ids", "Related items", "related", width="full"),
    "url": FieldDef("url", "URL", "url"),
    "status": FieldDef(
        "status", "Status", "select", options=["Active", "Inactive", "Planned", "Retired"]
    ),
    # configuration fields
    "configuration_type": FieldDef(
        "configuration_type",
        "Configuration Type",
        "select",
        options=[t["name"] for t in CONFIGURATION_TYPES],
        required=True,
        in_table=True,
    ),
    "model": FieldDef("model", "Model", "text", in_table=True),
    "serial_number": FieldDef("serial_number", "Serial Number", "text", in_table=True),
    "operating_system": FieldDef("operating_system", "Operating System", "text"),
    "primary_ip": FieldDef("primary_ip", "Primary IP", "text", in_table=True),
    "mac_address": FieldDef("mac_address", "MAC Address", "text"),
    "hostname": FieldDef("hostname", "Hostname", "text"),
    "cpu": FieldDef("cpu", "CPU", "text"),
    "ram": FieldDef("ram", "RAM", "text"),
    "storage": FieldDef("storage", "Storage", "text"),
    "capacity_tb": FieldDef("capacity_tb", "Capacity (TB)", "number"),
    "port_count": FieldDef("port_count", "Port Count", "number"),
    "firmware": FieldDef("firmware", "Firmware", "text"),
    "host": FieldDef("host", "Host", "text"),
    # configuration <-> network (maintained by app/netsync.py, never typed)
    "network_id": FieldDef("network_id", "Network", "network", width="full", in_table=True),
    "network_name": FieldDef("network_name", "Network name", "text", in_table=False),
    "subnet_id": FieldDef("subnet_id", "IPAM Subnet", "text", in_table=False),
    "vlan_id": FieldDef("vlan_id", "VLAN ID", "number"),
    # rack placement (maintained by the rack editor, not the generic form)
    "rack_id": FieldDef("rack_id", "Rack", "text", in_table=False),
    "rack_unit": FieldDef("rack_unit", "Rack Position (U)", "number", in_table=False),
    "rack_face": FieldDef(
        "rack_face", "Mounted face", "select", options=["Front", "Back"], in_table=False
    ),
    "rack_height": FieldDef("rack_height", "Height (U)", "number", in_table=False),
    "full_depth": FieldDef("full_depth", "Full depth", "bool", in_table=False),
    "vendor": FieldDef("vendor", "Vendor", "text"),
    "plan": FieldDef("plan", "Plan", "text"),
    "account_owner": FieldDef("account_owner", "Account Owner", "text"),
    "assigned_to": FieldDef("assigned_to", "Assigned To", "text"),
    "phone_number": FieldDef("phone_number", "Phone", "phone"),
    "purchased_at": FieldDef("purchased_at", "Purchase Date", "date"),
    "warranty_expires_at": FieldDef(
        "warranty_expires_at", "Warranty Expires", "date", in_table=False
    ),
    "licence_key": FieldDef("licence_key", "Licence Key", "text", secret=True),
    "licence_expires_at": FieldDef("licence_expires_at", "Licence Expires", "date"),
    "renewal_date": FieldDef("renewal_date", "Renewal Date", "date"),
    "rmm_link": FieldDef("rmm_link", "RMM Link", "url", width="full"),
    "psa_link": FieldDef("psa_link", "PSA Link", "url", width="full"),
    # contacts
    "title": FieldDef("title", "Job Title", "text", in_table=True),
    "email": FieldDef("email", "Email", "email", in_table=True),
    "phone": FieldDef("phone", "Phone", "phone"),
    "mobile": FieldDef("mobile", "Mobile", "phone"),
    "department": FieldDef("department", "Department", "text"),
    "location_id": FieldDef("location_id", "Location", "select"),
    "is_primary": FieldDef("is_primary", "Primary Contact", "bool"),
    # locations
    "address_1": FieldDef("address_1", "Address 1", "text", width="full"),
    "address_2": FieldDef("address_2", "Address 2", "text", width="full"),
    "city": FieldDef("city", "City", "text", in_table=True),
    "region": FieldDef("region", "State / Region", "text", in_table=True),
    "postal_code": FieldDef("postal_code", "Postal Code", "text"),
    "country": FieldDef("country", "Country", "text", in_table=True),
    "time_zone": FieldDef("time_zone", "Time Zone", "text"),
    # passwords
    "username": FieldDef("username", "Username", "text", in_table=True),
    "password": FieldDef("password", "Password", "password", secret=True),
    "otp_secret": FieldDef(
        "otp_secret",
        "OTP Secret (TOTP)",
        "password",
        secret=True,
        help="Base32 secret for 6-digit codes. Stored on disk as plain text.",
    ),
    "password_folder": FieldDef(
        "password_folder", "Folder", "select", options=PASSWORD_FOLDERS, in_table=True
    ),
    "password_url": FieldDef("password_url", "Login URL", "url"),
    "password_notes": FieldDef(
        "password_notes",
        "Notes",
        "markdown",
        width="full",
        placeholder="Rotation notes, MFA enrolment, where it is used…",
    ),
    # domains
    "registrar": FieldDef("registrar", "Registrar", "text", in_table=True),
    "registered_at": FieldDef("registered_at", "Registered", "date"),
    "expires_at": FieldDef("expires_at", "Expires", "date", in_table=True),
    "dns_provider": FieldDef("dns_provider", "DNS Provider", "text"),
    "auto_renew": FieldDef("auto_renew", "Auto Renew", "bool"),
    "nameservers": FieldDef("nameservers", "Nameservers", "textarea", width="full"),
    # ssl
    "common_name": FieldDef("common_name", "Common Name", "text", in_table=True),
    "issuer": FieldDef("issuer", "Issuer", "text", in_table=True),
    "valid_from": FieldDef("valid_from", "Valid From", "date"),
    "valid_to": FieldDef("valid_to", "Valid To", "date", in_table=True),
    "san": FieldDef("san", "Subject Alternative Names", "textarea", width="full"),
    # networks
    "network_type": FieldDef(
        "network_type",
        "Type",
        "select",
        options=["LAN", "WAN", "VLAN", "VPN", "Wi-Fi", "DMZ", "Other"],
        in_table=True,
    ),
    "subnet": FieldDef("subnet", "Subnet / CIDR", "text", in_table=True),
    "gateway": FieldDef("gateway", "Gateway", "text", in_table=True),
    "vlan_id": FieldDef("vlan_id", "VLAN ID", "number"),
    "dhcp_range": FieldDef("dhcp_range", "DHCP Range", "text"),
    # racks
    "location": FieldDef("location", "Location / site", "text", in_table=True),
    "u_height": FieldDef(
        "u_height", "Rack height (U)", "number", in_table=True, placeholder="42"
    ),
    "rack_width": FieldDef(
        "rack_width", "Width", "select", options=["19\u2033", "23\u2033", "10\u2033"], in_table=False
    ),
    "power_circuits": FieldDef(
        "power_circuits",
        "Power circuits",
        "textarea",
        width="full",
        placeholder="A: 16A \u00b7 B: 16A \u00b7 fed from UPS-01",
    ),
    # network <-> IPAM link
    "ipam_enabled": FieldDef(
        "ipam_enabled",
        "Track this network in IPAM",
        "switch",
        width="full",
        help=(
            "Creates an IPAM subnet for this network's CIDR and keeps the two "
            "in step. Switching it off keeps the subnet and only clears the link."
        ),
    ),
    # vendors
    "account_number": FieldDef("account_number", "Account Number", "text", in_table=True),
    "support_phone": FieldDef("support_phone", "Support Phone", "phone"),
    "support_email": FieldDef("support_email", "Support Email", "email"),
    "support_url": FieldDef("support_url", "Support Portal", "url"),
    "contract_expires_at": FieldDef("contract_expires_at", "Contract Expires", "date"),
    # websites
    "hosting_provider": FieldDef("hosting_provider", "Hosting Provider", "text", in_table=True),
    "cms": FieldDef("cms", "CMS", "text"),
    "admin_url": FieldDef("admin_url", "Admin URL", "url"),
    # documents
    "folder": FieldDef("folder", "Folder", "select", options=DOCUMENT_FOLDERS, in_table=True),
    # checklists
    "steps": FieldDef("steps", "Steps", "checklist", width="full"),
    # attachments
    "filename": FieldDef("filename", "File Name", "text", in_table=True),
}


def fields_for(collection: str, extra: list[dict] | None = None) -> list[FieldDef]:
    """Field list per collection, in display order."""
    defs: list[str]
    if collection == "configurations":
        defs = [
            "name",
            "configuration_type",
            "status",
            "model",
            "serial_number",
            "operating_system",
            "primary_ip",
            "mac_address",
            "hostname",
            "network_id",
            "cpu",
            "ram",
            "storage",
            "capacity_tb",
            "port_count",
            "firmware",
            "host",
            "assigned_to",
            "purchased_at",
            "warranty_expires_at",
            "rmm_link",
            "psa_link",
            "licence_key",
            "licence_expires_at",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "contacts":
        defs = [
            "name",
            "title",
            "department",
            "email",
            "phone",
            "mobile",
            "location_id",
            "is_primary",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "locations":
        defs = [
            "name",
            "address_1",
            "address_2",
            "city",
            "region",
            "postal_code",
            "country",
            "time_zone",
            "phone_number",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "passwords":
        defs = [
            "name",
            "username",
            "password",
            "otp_secret",
            "password_url",
            "password_folder",
            "description",
            "password_notes",
            "tags",
        ]
    elif collection == "domains":
        defs = [
            "name",
            "registrar",
            "registered_at",
            "expires_at",
            "auto_renew",
            "dns_provider",
            "nameservers",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "ssl_certificates":
        defs = [
            "common_name",
            "issuer",
            "valid_from",
            "valid_to",
            "san",
            "status",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "networks":
        defs = [
            "name",
            "network_type",
            "subnet",
            "gateway",
            "vlan_id",
            "dhcp_range",
            "ipam_enabled",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "racks":
        defs = [
            "name",
            "location",
            "u_height",
            "rack_width",
            "power_circuits",
            "status",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "vendors":
        defs = [
            "name",
            "account_number",
            "support_phone",
            "support_email",
            "support_url",
            "contract_expires_at",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "websites":
        defs = [
            "name",
            "url",
            "hosting_provider",
            "cms",
            "admin_url",
            "status",
            "description",
            "notes",
            "tags",
        ]
    elif collection == "documents":
        defs = ["name", "folder", "tags"]
    elif collection == "checklists":
        defs = ["name", "steps", "description", "tags"]
    elif collection == "attachments":
        defs = ["filename", "description", "tags"]
    elif collection == "organizations":
        defs = [
            "name",
            "description",
            "url",
            "phone_number",
            "address_1",
            "city",
            "region",
            "postal_code",
            "country",
            "tags",
        ]
    else:
        defs = ["name", "description", "tags"]

    out = [FIELD_CATALOGUE[k] for k in defs if k in FIELD_CATALOGUE]
    if extra:
        for raw in extra:
            out.append(
                FieldDef(**{k: v for k, v in raw.items() if k in FieldDef.__dataclass_fields__})
            )
    return out


def table_columns(collection: str) -> list[dict]:
    cols = []
    for fd in fields_for(collection):
        if fd.in_table:
            cols.append({"name": fd.name, "label": fd.label, "kind": fd.kind})
    return cols


def config_type_fields(type_name: str) -> list[str]:
    for t in CONFIGURATION_TYPES:
        if t["name"] == type_name:
            return t["fields"]
    return []


# Expiration sources: (collection, date field, label)
EXPIRATION_SOURCES = [
    ("domains", "expires_at", "Domain expiry"),
    ("ssl_certificates", "valid_to", "SSL certificate"),
    ("configurations", "warranty_expires_at", "Warranty"),
    ("configurations", "licence_expires_at", "Licence"),
    ("vendors", "contract_expires_at", "Contract"),
    ("flexible_assets", "renewal_date", "Renewal"),
]

# What can be linked to what now lives in app/linking.py as LINKABLE, which
# also covers IPAM subnets and racks. This list was the previous second
# source of truth; it is gone so the two can never disagree.

STATUS_TONES = {
    "active": "ok",
    "inactive": "muted",
    "planned": "info",
    "retired": "muted",
    "expired": "danger",
}


# ---------------------------------------------------------------------------
# Sidebar grouping for the organisation navigation
# (Core Assets / Procedures / Apps & Services).
# ---------------------------------------------------------------------------
SIDEBAR_GROUPS = [
    {
        "label": "Core Assets",
        "items": [
            ("configurations", "Configurations", "server"),
            ("locations", "Locations", "map-pin"),
            ("contacts", "Contacts", "users"),
            ("domains", "Domain Tracker", "globe"),
            ("ssl_certificates", "SSL Tracker", "shield"),
            ("passwords", "Passwords", "key"),
        ],
    },
    {
        "label": "Procedures",
        "items": [
            ("documents", "Documents", "file-text"),
            ("checklists", "Checklists", "check-square"),
        ],
    },
    {
        "label": "Apps & Services",
        "items": [
            ("flexible_assets", "Flexible Assets", "layers"),
            ("networks", "Networks", "network"),
            ("racks", "Racks", "server"),
            ("vendors", "Vendors", "truck"),
            ("websites", "Websites", "monitor"),
            ("attachments", "Files", "paperclip"),
        ],
    },
]
