# Agent guide

How to read and write this vault from a script or an AI agent. There are two
ways in, and they see the same data:

| Way in | Use it for |
| --- | --- |
| The files under `data/` | Reading everything at once, `grep`, bulk analysis, embeddings |
| The REST API | Creating, updating, uploading, searching |

`GET /api/v1/schema` tells you the exact field names and types for every
collection, so you never have to guess.

```bash
export DOCS_USER=admin
export DOCS_PASSWORD='…'
export DOCS_URL=http://127.0.0.1:8080
```

`jq` is used throughout the examples. Any URL containing `[` or `]` needs
`curl -g`, or curl reads the brackets as a glob and sends an empty request.

---

## Reading the files

```
data/
  index.json                    every record, flattened into one list
  activity.jsonl                audit log, one JSON object per line, oldest first
  settings.json                 branding and appearance
  flexible_asset_types/<id>.json
  organizations/<org-id>/
    organization.json
    <collection>/<id>.json      configurations, contacts, passwords, …
    documents/<id>.md           document bodies, real Markdown
    attachments/files/<id>__<original-name>    exact original bytes
    subnets/<id>.json, <id>.hosts.json         IPAM
    revisions/<collection>/<id>/<timestamp>.json
  trash/<timestamp>-<collection>-<id>/
```

### Start with the index

`data/index.json` is a flat list of every record, so one `jq` beats ten `find`s:

```bash
jq -r '.entries[] | "\(.collection)\t\(.organization)\t\(.title)\t\(.url)"' data/index.json
jq -r '.entries[] | select(.collection=="documents") | .search_text' data/index.json | head
```

Each entry has `type`, `collection`, `id`, `organization_id`, `organization`,
`title`, `subtitle`, `updated_at`, `tags`, `url`, and — for documents — a
`search_text` excerpt of the body.

The index is a **cache**. If you write files by hand, rebuild it afterwards:

```bash
curl -u "$DOCS_USER:$DOCS_PASSWORD" -X POST "$DOCS_URL/settings/reindex"
```

### Documents are just Markdown

```bash
# every runbook that mentions a firewall
grep -ril "firewall" data/organizations/*/documents/*.md

# read one
cat data/organizations/northwind-traders/documents/doc_firewall_rules_summary.md
```

### Attachments are the original file, byte for byte

The metadata JSON records `filename`, `stored_name`, `size`, `mime_type` and
`extension`; the bytes live next to it in `attachments/files/<stored_name>`.

---

## Asking for the schema

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/schema" \
  | jq '.fields.configurations'
```

For every collection you get `name`, `label`, `kind`, `options`, `required` and
`in_table` — the same definitions the web forms use — plus the on-disk layout and
where expiration dates come from.

---

## Calling the API

Same Basic Auth as the web UI. A few conventions:

- Envelope: `{"data": {"id", "type", "attributes", "relationships"}}`
- Paging: `?page[number]=1&page[size]=50` (`page` / `page_size` also work).
  URLs with brackets need `curl -g`, or curl silently sends an empty request
- Filtering: `?filter[name]=DC01` (substring, case-insensitive), plus
  `?organization_id=…`
- Sorting: `?sort=name` or `?sort=-updated_at`
- Errors: `{"errors":[{"status","title","detail"}]}` with 404 or 422

Resources live at `/api/v1/{resource}`: `organizations`, `configurations`,
`contacts`, `locations`, `passwords`, `domains`, `ssl-certificates`,
`flexible-assets`, `flexible-asset-types`, `documents`, `attachments`,
`networks`, `vendors`, `websites`, `checklists`.

### Recipes

```bash
# every organization, newest first
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/organizations?sort=-updated_at" | jq '.data[].attributes.name'

# one client's servers, filtered and paged
curl -sg -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/configurations?organization_id=northwind-traders&filter[name]=DC&page[size]=5" \
  | jq '.data[] | {id, name: .attributes.name, ip: .attributes.primary_ip}'

# create a server
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders","name":"NW-DC03",
       "configuration_type":"Server","serial_number":"ABC123","primary_ip":"10.10.1.12"}}}' \
  "$DOCS_URL/api/v1/configurations" | jq '.data.id'

# write a document (the body lands in <id>.md on disk)
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders",
       "name":"Patch Window Policy","folder":"Procedures",
       "body_markdown":"# Patch Window\n\nEvery second Tuesday, 20:00–23:00."}}}' \
  "$DOCS_URL/api/v1/documents" | jq '.data.id'

# upload a file, then prove the bytes came back unchanged
ATT=$(curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  -F organization_id=northwind-traders -F file=@./setup.exe \
  "$DOCS_URL/api/v1/attachments/upload" | jq -r '.data.id')
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/attachments/$ATT/download" -o setup-roundtrip.exe

# what expires in the next 60 days
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/expirations?within_days=60" | jq '.data[] | {title, date, days}'
```

### Document bodies

`GET /api/v1/documents/{id}` includes `attributes.body_markdown`. `PATCH` it and
the `.md` file is rewritten, with the previous version snapshotted first.

---

## Fields, collection by collection

The authoritative list is always `/api/v1/schema` or `app/schemas.py`. This is
the quick reference:

**configurations** — `name`, `configuration_type` (Server, Workstation,
Firewall, Router, Switch, Access Point, Printer, NAS, SAN, VM, Cloud Service,
Application, Mobile Device, UPS, Other), `status`, `model`, `serial_number`,
`operating_system`, `primary_ip`, `mac_address`, `hostname`, `cpu`, `ram`,
`storage`, `capacity_tb`, `port_count`, `firmware`, `host`, `assigned_to`,
`purchased_at`, `warranty_expires_at`, `rmm_link`, `psa_link`, `licence_key`,
`licence_expires_at`, `description`, `notes` (Markdown), `tags`, `related_ids`.

**passwords** — `name`, `username`, `password`, `otp_secret` (base32 TOTP),
`password_url`, `password_folder` (Domain, Email, Firewall, Hypervisor,
Local Admin, Network, RMM, Router, Server, Website, Wi-Fi, Other),
`description`, `password_notes` (Markdown), `tags`.

**documents** — `name`, `folder` (Onboarding, Offboarding, Procedures, Network,
Security, Disaster Recovery, Projects, Vendor Notes), `tags`, plus the body in
`body_markdown` / `<id>.md`.

**attachments** — `filename`, `stored_name`, `size`, `mime_type`, `extension`,
`description`, `tags`.

**domains** — `name`, `registrar`, `registered_at`, `expires_at`, `auto_renew`,
`dns_provider`, `nameservers`.

**ssl_certificates** — `common_name`, `issuer`, `valid_from`, `valid_to`, `san`,
`status`.

**contacts** — `name`, `title`, `department`, `email`, `phone`, `mobile`,
`location_id`, `is_primary`.

**locations** — `name`, `address_1`, `address_2`, `city`, `region`,
`postal_code`, `country`, `time_zone`.

**networks** — `name`, `network_type`, `subnet`, `gateway`, `vlan_id`,
`dhcp_range`.

**vendors** — `name`, `account_number`, `support_phone`, `support_email`,
`support_url`, `contract_expires_at`.

**websites** — `name`, `url`, `hosting_provider`, `cms`, `admin_url`, `status`.

**checklists** — `name`, `steps` (a list of `{label, done}`), `description`.

**flexible_assets** — `name`, `flexible_asset_type_id`,
`flexible_asset_type_name`, plus whatever fields that type defines.

Every record also carries `id`, `organization_id`, `created_at`, `created_by`,
`updated_at`, `updated_by`, `revision`, `archived`, `tags` and `related_ids`.

### IPAM

Subnets and addresses are not regular records, so they have their own reads:

```bash
# every organization's subnets, with utilisation
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/ipam" | jq

# one subnet: metadata, stats and every address row
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/ipam/northwind-traders/sub_10_10_1_0_24" | jq '.data.hosts[] | select(.status != "free")'
```

Address statuses: `free`, `device`, `vm`, `container`, `reserved`, `gateway`,
`dns`, `dhcp`, `static`, `offline`.

---

## Networks and their IPAM subnet are the same fact

A Network record and an IPAM subnet are two views of one thing, joined by
`network.subnet_id <-> subnet.id`. Never create one without the other by hand —
`app/netsync.py` keeps them in step, and `resync_org()` re-derives every link.

The join is by **CIDR** on the network side and by **address** on the
configuration side:

```bash
# a network, its subnet, utilisation and every device on it — one call
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/networks/northwind-traders/net_northwind_hq_lan/ipam" | jq

# what you get back
#   .data.ipam_enabled          true/false
#   .data.subnet               the IPAM subnet record (network, vlan, gateway…)
#   .data.stats                {total, used, free, percent, counts}
#   .data.devices[]            configurations whose primary_ip is inside the CIDR
```

A configuration inside a network's CIDR carries `network_id`, `network_name`
and `vlan_id`; the IPAM host row carries `configuration_id`. To link a device by
hand, write it in **both** places or just set `primary_ip` and call
`POST /settings/networks/resync`.

## Racks

A rack is a normal record in the `racks` collection (name, `u_height`,
location, power notes). Its contents are two sidecar documents:

```
racks/<id>.devices.json   placed devices: unit, height, face, ports, children
racks/<id>.links.json     cables: from/to device+port, vlan_id, media
```

`list_records` skips these — they are not records, and treating them as such is
how you get phantom racks.

```bash
# every rack with utilisation
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/racks/northwind-traders" | jq

# one rack, whole: devices with ports, resolved cables, VLAN legend
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/racks/northwind-traders/rck_20260101090000_ab12cd" | jq '.data.devices[] | {label, unit, height}'
```

Placement rules worth knowing before you edit `devices.json`:

- `unit` is the **bottom** U of the device; U1 is the floor of the rack.
- `unit + height - 1` must not exceed the rack's `u_height`.
- Two devices may share a U only on **opposite `face`** values, and only if
  neither has `full_depth: true`.
- `children` are VMs / containers / services on a host: `{id, label, kind, ip,
  configuration_id}`. They do not occupy rack units.

Cable colours are derived, never stored: `racks.vlan_colour(vlan_id)` maps a VLAN
to a stable hex, so the same VLAN is the same colour on every rack.

**Ports are a device property, not free text.** `ports` is `[{id, name, kind}]`.
A device gets the stock set for its type when it is mounted, sized from its linked
configuration's `port_count` if one is set. `ports_inherit: true` means the count
follows the configuration; leave it false and the device keeps its own.

Shrinking a port list is refused when a cable occupies a port that would vanish —
the request names the ports in use. Disconnect them first, then shrink.

### What a rack edit writes back

The rack is authoritative; the configuration carries a derived copy. After any rack
edit, `app/rack_links.py` stamps these on the configuration:

| Field | Meaning |
|---|---|
| `rack_id`, `rack_unit`, `rack_face`, `rack_height`, `rack_label` | where the device sits |
| `rack_host_device`, `rack_host_label` | set when the configuration is a *guest* on another device |
| `rack_cables` | how many cables touch it |
| `vlan_ids` | distinct VLANs across those cables, sorted |

Read them; do not write them. If they are stale (an import, a hand-edited rack
file), repair them with `POST /settings/networks/resync`, which also re-derives
every network and IPAM link.

### Checklist steps over the API

A checklist's `steps` is `[{label, done}]`. Ticking one step without rewriting the
list:

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST \
  -d 'index=0&done=1' \
  "$DOCS_URL/o/northwind-traders/checklists/chk_new_starter_day_one_it_checklist/step"
```

It returns `{ok, done, completed, total, percent}`. An out-of-range index is a
clean `404`, not a crash. The change goes through the normal update path, so it
appears in the record's revisions.

---

## Related items

`related_ids` is a list of `"<collection>:<id>"` strings, for example
`["configurations:cfg_nw_dc01", "passwords:pwd_nw_domain_admin"]`. The UI shows
the link from both sides, so when writing you only need to set one direction.

---

## Rules if you edit files directly

1. **Keep the file names.** `<id>.json` and `<id>.md` *are* the IDs; other
   records point at them through `related_ids` and `index.json`.
2. **Do not delete anything in `revisions/`** unless you want to lose history.
3. **Reindex after writing.** `POST /settings/reindex`, or
   `python manage.py reindex`. Otherwise search and list views will not see it.
4. **Verify when you are done.** `python manage.py verify` checks that every
   JSON, `.md` and attachment is readable and that no metadata points at a
   missing file.

---

## Theme tokens: fills versus text

`appearance.palette` in `settings.json` holds six seed colours per mode, and
`/static/instance/palette.css` expands them. Two things surprise people writing
CSS against it:

* **`--blue-600` and `--orange-500` are fills, not text colours.** They are what
  paints a button, a switch track or a dot. A preset may deliberately use a
  bright fill (the dark-mode accents are reused in light mode, so a primary
  button looks the same in both themes).
* **Use `--accent-text` when the accent *is* the text** — links, active tabs,
  active facets. It is the same hue pushed dark enough (or light enough, in dark
  mode) to clear WCAG AA on a card. A light teal is a fine button and a 1.9:1
  link, so the two cannot share one value.
* **Button labels use `--text-inv` / `--alt-text-inv`**, which are chosen by
  measured contrast, not a luminance threshold. On a pale accent that is black;
  on a deep one it is white. Never hardcode `#fff` on an accent fill.

Related tokens: `--accent-hover` / `--accent-alt-hover` (derived to be visibly
different from the fill), `--accent-rgb` / `--accent-alt-rgb` (for `rgba()`),
`--sidebar-text`, `--text-2`, `--text-3`.

---

## Speaking the upstream (IT Glue) dialect

If the agent already knows the IT Glue API, nothing new to learn. Ask for the
upstream shape and you get kebab-case attributes and upstream pagination links:

```bash
# per request
curl -sg -u "$DOCS_USER:$DOCS_PASSWORD" \
  -H 'Accept: application/vnd.api+json' \
  "$DOCS_URL/api/v1/configurations?page[number]=1&page[size]=25&sort=-updated-at" | jq

# or with a query param
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/passwords?format=itglue&filter[name]=domain" | jq
```

Incoming payloads are translated too, so a script written against IT Glue can
create records here unchanged:

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{
       "organization-id":"northwind-traders","name":"NW-NAS02",
       "configuration-type-name":"NAS","serial-number":"SYN-2","primary-ip":"10.10.1.21"}}}' \
  "$DOCS_URL/api/v1/configurations" | jq
```

Reference lists for populating dropdowns:

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/configuration-types" | jq '.data[].id'
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/password-folders" | jq '.data[].id'
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/document-folders" | jq '.data[].id'
```

`GET /api/v1/itglue` returns the full mapping: which upstream resources exist
here, which do not, and the three deliberate differences — ids are strings,
filtering is substring rather than exact-match, and there is no PSA/RMM sync.

| Native (what is on disk) | Upstream attribute |
| --- | --- |
| `organization_id` | `organization-id` |
| `configuration_type` | `configuration-type-name` |
| `serial_number` | `serial-number` |
| `primary_ip` | `primary-ip` |
| `mac_address` | `mac-address` |
| `model` | `model-name` |
| `operating_system` | `operating-system-name` |
| `warranty_expires_at` | `warranty-expires-at` |
| `purchased_at` | `purchased-at` |
| `expires_at` | `expiration-date` |
| `password_folder` | `password-folder-name` |
| `folder` (documents) | `document-folder-name` |
| `filename` | `attachment-file-name` |
| `mime_type` | `attachment-content-type` |
| `size` | `attachment-file-size` |
| `body_markdown` | `rendered-content` |
| `related_ids` | `related-items` (relationship) |

On disk, always use the **native** names — that is what `store.get_record()` and
the web forms read.
