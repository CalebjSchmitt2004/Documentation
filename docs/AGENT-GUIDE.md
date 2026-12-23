# Agent guide — working with the vault

This vault is designed so an AI agent can read and write it without special
tooling. Three access paths, all backed by the same data:

| Path | Best for |
| --- | --- |
| The filesystem under `data/` | Reading everything at once, `grep`, bulk analysis, embeddings |
| `GET /api/v1/schema` | Discovering exact field names and types |
| The REST API | Creating, updating, uploading, searching |

Set these first:

```bash
export DOCS_USER=admin
export DOCS_PASSWORD='…'
export DOCS_URL=http://127.0.0.1:8080
```

---

## 1. Reading the filesystem

```
data/
  index.json                     flat list of every record
  activity.jsonl                 one JSON object per line, newest last
  flexible_asset_types/<id>.json
  organizations/<org-id>/
    organization.json
    <collection>/<id>.json
    documents/<id>.md            ← document bodies
    attachments/files/<id>__<name>   ← original bytes
    revisions/<collection>/<id>/<timestamp>.json
```

### The index is the fastest way in

```bash
jq -r '.entries[] | "\(.collection)\t\(.organization)\t\(.title)\t\(.url)"' data/index.json
jq '.entries[] | select(.collection=="documents") | .search_text' data/index.json
```

Each entry has `type`, `collection`, `id`, `organization_id`, `organization`,
`title`, `subtitle`, `updated_at`, `tags`, `url`, and — for documents — a
`search_text` excerpt of the Markdown body.

If you write files directly, rebuild the index afterwards:

```bash
curl -u "$DOCS_USER:$DOCS_PASSWORD" -X POST "$DOCS_URL/settings/reindex"
```

### Documents are Markdown

```bash
# every runbook with a heading mentioning firewall
grep -ril "firewall" data/organizations/*/documents/*.md

# read one
cat data/organizations/northwind-traders/documents/doc_firewall_rules_summary.md
```

### Attachments are the exact original file

The metadata JSON records `filename`, `stored_name`, `size`, `mime_type` and
`extension`; the bytes live at `attachments/files/<stored_name>`.

---

## 2. Discovering the schema

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/schema" | jq '.fields.configurations'
```

The response contains, for every collection, the field list with `name`,
`label`, `kind`, `options`, `required` and `in_table` — the same definitions the
web forms use — plus the on-disk layout and the expiration sources.

---

## 3. API conventions

* Envelope: `{"data": {"id", "type", "attributes", "relationships"}}`
* Pagination: `?page[number]=1&page[size]=50` (`page`/`page_size` also accepted)
* Filtering: `?filter[name]=DC01` (substring, case-insensitive), plus
  `?organization_id=…`
* Sorting: `?sort=name` or `?sort=-updated_at`
* Errors: `{"errors":[{"status","title","detail"}]}` with 404/422

Resource names for `/api/v1/{resource}`: `organizations`, `configurations`,
`contacts`, `locations`, `passwords`, `domains`, `ssl-certificates`,
`flexible-assets`, `flexible-asset-types`, `documents`, `attachments`,
`networks`, `vendors`, `websites`, `checklists`.

### Examples that work

```bash
# 1. every organization, newest first
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/organizations?sort=-updated_at" | jq '.data[].attributes.name'

# 2. configurations of one client, filtered and paged
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/configurations?organization_id=northwind-traders&filter[name]=DC&page[size]=5" \
  | jq '.data[] | {id, name: .attributes.name, ip: .attributes.primary_ip}'

# 3. create a server
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders","name":"NW-DC03",
       "configuration_type":"Server","serial_number":"ABC123","primary_ip":"10.10.1.12"}}}' \
  "$DOCS_URL/api/v1/configurations" | jq '.data.id'

# 4. write a document (body goes to <id>.md on disk)
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders",
       "name":"Patch Window Policy","folder":"Procedures",
       "body_markdown":"# Patch Window\n\nEvery second Tuesday, 20:00–23:00."}}}' \
  "$DOCS_URL/api/v1/documents" | jq '.data.id'

# 5. upload an installer and get its exact bytes back
ATT=$(curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  -F organization_id=northwind-traders -F file=@./setup.exe \
  "$DOCS_URL/api/v1/attachments/upload" | jq -r '.data.id')
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/attachments/$ATT/download" -o setup-roundtrip.exe

# 6. what expires in the next 60 days
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/expirations?within_days=60" | jq '.data[] | {title, date, days}'
```

### Reading a document body

`GET /api/v1/documents/{id}` includes `attributes.body_markdown`. `PATCH` with
`body_markdown` rewrites the `.md` file and snapshots the previous version.

---

## Field notes per collection

The authoritative list is `/api/v1/schema` or `app/schemas.py`. Quick reference:

**configurations** — `name`, `configuration_type` (Server, Workstation, Firewall,
Router, Switch, Access Point, Printer, NAS, VM, Cloud Service, Application,
Mobile Device, UPS, Other), `status`, `model`, `serial_number`,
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

**checklists** — `name`, `steps` (list of `{label, done}`), `description`.

**flexible_assets** — `name`, `flexible_asset_type_id`,
`flexible_asset_type_name`, plus whatever fields the type defines.

Every record also has `id`, `organization_id`, `created_at`, `created_by`,
`updated_at`, `updated_by`, `revision`, `archived`, `tags`, `related_ids`.

---

## Related items

`related_ids` is a list of `"<collection>:<id>"` strings, e.g.
`["configurations:cfg_…", "passwords:pwd_…"]`. The UI shows links from both
sides; when you write the API you only need to set one direction.

## House rules if you are editing on disk

1. Keep the file names — `<id>.json` and `<id>.md`. IDs are referenced by
   `related_ids` and by `index.json`.
2. Do not delete inside `revisions/` if you want history.
3. After any direct write, `POST /settings/reindex` (or
   `python manage.py reindex`) so search and list views see your change.
4. `python manage.py verify` checks that every JSON, `.md` and attachment is
   readable and that no attachment metadata points at a missing file.

---

## 10. Talking to it in the upstream (IT Glue) dialect

If the agent already knows the IT Glue API, nothing new needs learning:

```bash
# kebab-case attributes, upstream pagination links
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  -H 'Accept: application/vnd.api+json' \
  "$DOCS_URL/api/v1/configurations?page[number]=1&page[size]=25&sort=-updated-at" | jq

# same thing with a query param
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/passwords?format=itglue&filter[name]=domain" | jq

# write with upstream attribute names
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{
       "organization-id":"northwind-traders","name":"NW-NAS02",
       "configuration-type-name":"NAS","serial-number":"SYN-2","primary-ip":"10.10.1.21"}}}' \
  "$DOCS_URL/api/v1/configurations" | jq
```

Reference resources for populating dropdowns:

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/configuration-types" | jq '.data[].id'
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/password-folders" | jq '.data[].id'
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" "$DOCS_URL/api/v1/document-folders" | jq '.data[].id'
```

`GET /api/v1/itglue` returns the full mapping: which upstream resources exist
here, which do not, and the three deliberate differences (string ids,
substring filtering, no PSA/RMM sync).

Attribute name map (native ⇄ upstream), for the fields both share:

| Native (JSON on disk) | Upstream attribute |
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

On disk, always use the **native** names — that is what `store.get_record()`
and the web forms read.
