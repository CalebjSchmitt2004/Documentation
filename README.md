# Documentation

A self-hosted documentation vault for homelabs and small IT shops.
**Organizations** hold **configurations**, **credentials**, **documents**,
**contacts**, **flexible assets** and **files**, with revisions, an audit trail
and a fast global search.

Every record is a plain file on disk — JSON for structure, real Markdown for
document bodies, and the exact original bytes for uploads. No database, no
proprietary binary. An AI agent (or you, with `grep`) can read the entire vault
without the app running.

> Inspired by the ideas behind commercial MSP documentation tools. This is an
> independent, from-scratch implementation built for self-hosting, and is not
> affiliated with or endorsed by any of them.

---

## Contents

- [What you get](#what-you-get)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Data on disk](#data-on-disk)
- [The API](#the-api)
- [AI agent integration](#ai-agent-integration)
- [Maintenance CLI](#maintenance-cli)
- [Security](#security)
- [Backups](#backups)
- [Project layout](#project-layout)
- [Development](#development)

---

## What you get

**Records.** Every organization folder can hold:

| Collection | What it is |
| --- | --- |
| Configurations | Assets: servers, firewalls, workstations, NAS, VMs, cloud services, applications. 14 configuration types, each with its own field set, plus serials, IPs, warranty and licence expiry dates. |
| Passwords | Credential vault with folders, usernames, passwords, login URLs, **TOTP** secrets (with a QR enrolment flow) and Markdown notes. |
| Documents | Markdown documents in folders, with a formatting toolbar, live preview, full-text search over the body, and a revision on every save. |
| Files | Attachments and installers of **any** type, stored byte-for-byte with size, MIME type and extension recorded. |
| Contacts | The people at a client: title, department, email, phone, mobile, primary flag. |
| Locations | Sites and addresses. |
| Domains | Registrar, registration and expiry dates, DNS provider, nameservers, auto-renew. |
| SSL Certificates | Common name, issuer, validity window, SANs. |
| Flexible Assets | Your own record types — define the fields once, use them in every organization. |
| Networks | Subnets, gateways, VLANs, DHCP ranges. |
| Vendors | Suppliers with account numbers, support contacts and contract expiry. |
| Websites | Hosted sites, CMS, admin URL, hosting provider. |
| Checklists | Repeatable procedures with tickable steps. |

**Around the records.**

- **Expirations dashboard** — domains, certificates, warranties, licences and
  contracts, colour-coded by how soon they bite (expired / 30 days / 90 days).
- **Related items** — link any record to any other; links show on both sides.
- **Revision history** — every update snapshots the previous state (documents
  snapshot their Markdown too) and can be restored.
- **Activity log** — append-only JSONL of every create, update, delete and
  download, filterable per organization.
- **Trash** — deletions move to `data/trash/`, nothing is purged automatically.
- **Global search** — press `/` or `⌘K` anywhere for a command palette over
  record names, document bodies, usernames and file names.
- **Per-organization export** — one click to a self-describing JSON bundle.
- **Light and dark themes**, dark navy chrome, dense tables.
- **Upstream API compatibility** — speaks the JSON:API envelopes and
  kebab-case attribute names used by IT Glue's public API, so scripts written
  against it can be pointed at this vault. See
  [API compatibility](#api-compatibility).

---

## Quick start

### Docker (recommended)

```bash
git clone <this repo> itglue && cd itglue
cp .env.example .env
# edit .env: set a strong DOCS_PASSWORD and a random DOCS_SECRET_KEY
docker compose up -d --build
open http://127.0.0.1:8080
```

Generate a secret with `python3 -c "import secrets;print(secrets.token_urlsafe(48))"`.

On first run the vault is empty and you land on a welcome page that creates your
first organization and (optionally) three starter flexible asset types.

### Without Docker

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

export DOCS_USER=admin
export DOCS_PASSWORD='change-me-now'
export DOCS_SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"
.venv/bin/python run.py            # http://0.0.0.0:8080
```

Production-ish without Docker:

```bash
.venv/bin/pip install gunicorn
.venv/bin/gunicorn -c gunicorn.conf.py 'app:create_app()'
```

### Your first run

There is **no data in the repository**. On first start the app creates an empty
vault in `data/` (just `index.json` and `activity.jsonl`) and, after you sign in,
sends you to a welcome page that creates your first organization. Nothing is
seeded, nothing is demo content, and there is nothing to clean up.

If you delete `data/` at any point you get the same clean state back.

### Optional: load demo content

For a demo or screenshots you can populate a throwaway vault — safe to run any
time, and it never touches an existing install unless you point it at it:

```bash
PYTHONPATH=. .venv/bin/python seed.py --reset                     # into ./data
PYTHONPATH=. .venv/bin/python seed.py --data /tmp/demo --reset    # somewhere else
```

Three organizations, 14 configurations, 10 credentials, 8 long-form Markdown
runbooks, expiring domains and certificates, flexible assets and real attachment
files. Deterministic, so demos and screenshots are repeatable.

To get back to a clean install afterwards: `rm -rf data`.

---

## Configuration

All settings are environment variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DOCS_USER` | `admin` | Administrator username (also the break-glass account in multi-user mode). |
| `DOCS_PASSWORD` | `changeme` | Administrator password. **Change this.** |
| `DOCS_AUTH_MODE` | `login` | `login` = themed sign-in page at `/login`. `basic` = legacy native HTTP Basic Auth dialog. |
| `DOCS_SESSION_DAYS` | `30` | How long "keep me signed in" lasts. |
| `DOCS_SECRET_KEY` | dev placeholder | Signs the session cookie. Set a random value. |
| `DOCS_SESSION` | `true` | Give the browser a signed cookie so the dialog does not reappear on every click. Basic Auth is still checked on every request. |
| `DOCS_DATA_DIR` | `./data` | Where the vault lives. |
| `DOCS_MAX_UPLOAD_MB` | `512` | Upload ceiling in MB. |
| `DOCS_PAGE_SIZE` | `25` | Rows per page in lists. |
| `DOCS_THEME` | `light` | Default theme (`light` or `dark`). |
| `DOCS_TRUST_PROXY_AUTH` | `false` | Trust an upstream proxy's auth header instead of Basic Auth. See [Security](#security). |
| `DOCS_TRUST_PROXY_AUTH_HEADER` | `X-Forwarded-User` | The header to read when the above is on. |
| `DOCS_HOST` / `DOCS_PORT` | `0.0.0.0` / `8080` | Dev server bind address. |
| `APP_NAME` | `Documentation` | Name shown in the UI. |

---

## Branding, themes and access

Everything below is set from **Settings** and stored in `data/settings.json`, so
it survives restarts and can be edited by hand. Environment variables remain the
fallback, which means Settings always wins.

**Branding** — application name (updates the sidebar, every page title, the
favicon and the sign-in page), tagline, logo initials, badge shape, and an
uploaded logo image (PNG/JPEG/WEBP/GIF/SVG, ≤1 MB). The file lands in
`data/instance/logo.*` and replaces the generated favicon.

**Colour ways** — five presets plus a custom editor. You choose six seed
colours per mode (accent, sidebar, secondary accent, surface, page background,
text) and everything else — hover tints, borders, soft badge backgrounds,
readable text on the accent, shadows — is derived for light *and* dark
automatically. The result is served as a generated stylesheet at
`/static/instance/palette.css`, so the app and the login page share one source
of truth.

**Organization structure** — two shapes for the vault itself:

* *Multi-organization* (default) — document many clients. The sidebar lists each
  organization with its own tree, and each collection has an all-organizations
  view.
* *Single organization* — one organization **is** the vault, for a homelab or a
  single business. The Organizations page and the client tree disappear; the
  sidebar becomes Overview, Search, then the collections directly (Core Assets,
  Procedures, Apps & Services), then Activity, Trash and Settings. You pick which
  organization is the vault in Settings → Access.

Switching never moves or deletes anything — it only changes what is shown, so you
can flip back and forth freely.

**Accounts** are a separate switch, independent of the structure. With accounts
off there is a single shared login and the sign-in page asks only for a password.
Turn them on to add accounts in `data/users.json` with a scrypt hash, a role
(admin / editor / viewer) and optional per-organization access. The environment
account always works, so you cannot lock yourself out.

**Your own password** can be changed at any time from the avatar menu in the top
right → *Change password*. That stores a scrypt hash in `data/settings.json`,
which then takes precedence over `DOCS_PASSWORD`; changing it signs out every
other browser.

**The sign-in page** at `/login` is a full page themed by your palette, with the
logo, tagline, a password reveal toggle and "keep me signed in". HTTP Basic Auth
is still accepted on every route, so scripts and monitoring keep working —
`curl -u user:pass` needs no changes.

---

## Data on disk

```
data/
  settings.json                     ← branding, palette, access mode
  users.json                        ← only in multi-user mode (scrypt hashes)
  instance/logo.png                 ← uploaded logo
  index.json                        flat export of every record (for agents;
                                    the app itself scans directories)
  activity.jsonl                    append-only audit log, one JSON object per line
  flexible_asset_types/
    <type-id>.json
  organizations/
    <org-id>/
      organization.json
      configurations/<id>.json
      contacts/<id>.json
      locations/<id>.json
      passwords/<id>.json
      domains/<id>.json
      ssl_certificates/<id>.json
      flexible_assets/<id>.json
      documents/<id>.json           metadata
      documents/<id>.md             ← the document body, real Markdown
      attachments/<id>.json         metadata (filename, size, mime, sha)
      attachments/files/<id>__<original-name>   ← exact original bytes
      networks/<id>.json
      vendors/<id>.json
      websites/<id>.json
      checklists/<id>.json
      revisions/<collection>/<id>/<timestamp>.json   (+ .md for documents)
  trash/
    <timestamp>-<collection>-<id>/  deleted records and their files
```

A configuration record looks like this:

```json
{
  "id": "cfg_20260114_9f2c41",
  "organization_id": "northwind-traders",
  "name": "NW-DC01",
  "configuration_type": "Server",
  "status": "Active",
  "model": "Dell PowerEdge R650",
  "serial_number": "7T2K9M3",
  "operating_system": "Windows Server 2022 Standard",
  "primary_ip": "10.10.1.10",
  "cpu": "2 × Xeon Silver 4310",
  "ram": "64 GB",
  "storage": "2 × 960 GB SSD RAID1",
  "warranty_expires_at": "2027-01-06",
  "rmm_link": "",
  "tags": ["server", "production"],
  "related_ids": ["passwords:pwd_nw_domain_admin"],
  "created_at": "2026-01-14T09:12:04Z",
  "created_by": "admin",
  "updated_at": "2026-06-02T15:41:19Z",
  "updated_by": "admin",
  "revision": 4,
  "archived": false
}
```

And a document body is just a file you can open in any editor:

```markdown
# Backup & Restore Procedure — Northwind Traders

## 1. Scope
Covers Veeam B&R 12 on **NW-BKP01** …

| Job | Source | Target | Retention |
| --- | --- | --- | --- |
| NW-Nightly-VMs | vSphere cluster | NAS-01 | 30 days |
```

**Consequences worth knowing:**

- `rsync`, `tar`, `git` and `grep` all work on the vault.
- The index is a cache. Edit files by hand, then rebuild it (`manage.py reindex`
  or the button in Settings).
- Document bodies are `*.md`, so an LLM can be pointed straight at the folder.

---

## The API

A JSON:API-flavoured REST mirror of everything, authenticated with the same
Basic Auth.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/` | Index of resources and conventions. |
| `GET /api/v1/schema` | Machine-readable schema: every collection, every field, plus the storage layout. |
| `GET /api/v1/openapi.json` | OpenAPI 3 stub. |
| `GET/POST /api/v1/{resource}` | List / create. |
| `GET/PATCH/DELETE /api/v1/{resource}/{id}` | Show / update / delete. |
| `POST /api/v1/attachments/upload` | Multipart upload (`organization_id`, `file`). |
| `GET /api/v1/attachments/{id}/download` | Exact bytes, original filename. |
| `GET /api/v1/search?q=` | Search across records and document bodies. |
| `GET /api/v1/expirations?within_days=90` | Upcoming expirations. |

Resources: `organizations`, `configurations`, `contacts`, `locations`,
`passwords`, `domains`, `ssl-certificates`, `flexible-assets`,
`flexible-asset-types`, `documents`, `attachments`, `networks`, `vendors`,
`websites`, `checklists`.

```bash
curl -u "$DOCS_USER:$DOCS_PASSWORD" \
  'http://localhost:8080/api/v1/configurations?organization_id=northwind-traders&page[size]=10&sort=name'

curl -u "$DOCS_USER:$DOCS_PASSWORD" -X POST \
  -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders","name":"NW-DC03","configuration_type":"Server"}}}' \
  http://localhost:8080/api/v1/configurations

curl -u "$DOCS_USER:$DOCS_PASSWORD" -F organization_id=northwind-traders \
  -F file=@./installer.exe http://localhost:8080/api/v1/attachments/upload
```

Pagination is `page[number]` + `page[size]` (also accepts `page` / `page_size`),
filtering is `filter[field]=value`, sorting is `sort=field` or `sort=-field`.

---

## API compatibility

IT Glue's public API is JSON:API with **kebab-case** attribute names
(`organization-id`, `configuration-type-name`, `serial-number`,
`warranty-expires-at`). This clone's native dialect is snake_case. Ask for the
upstream shape and you get it:

```bash
# kebab-case attributes + upstream pagination links
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  -H 'Accept: application/vnd.api+json' \
  "$DOCS_URL/api/v1/configurations?page[number]=1&page[size]=50" | jq
# or, equivalently:
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/configurations?format=itglue" | jq
```

Incoming payloads are translated too, so a script written against the IT Glue API
can create records as-is:

```bash
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" -X POST -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{
        "organization-id":"northwind-traders",
        "name":"NW-DC03",
        "configuration-type-name":"Server",
        "serial-number":"ABC123",
        "primary-ip":"10.10.1.12"}}}' \
  "$DOCS_URL/api/v1/configurations"
```

The upstream reference resources are available read-only, so dropdowns and
scripts that populate from them work: `configuration-types`,
`configuration-statuses`, `password-folders`, `document-folders`.

`GET /api/v1/itglue` lists exactly which upstream resources are implemented and
which are not (`users`, `groups`, `exports`, `user-metrics`, `psa`-related and
so on). Differences to be aware of: ids are strings here, filtering is
substring rather than exact-match, and there is no PSA/RMM sync.

---

## AI agent integration

Three ways in, all reading the same data:

1. **The filesystem.** Point the agent at `data/`. Documents are `.md`, records
   are `.json`, uploads are the original files. `data/index.json` is a
   pre-flattened list of every record with a URL, subtitle and document-body
   excerpt — convenient, but regenerated from disk, never the source of truth.
2. **`GET /api/v1/schema`.** Exact field names, kinds and options per collection,
   so the agent does not have to guess.
3. **The REST API.** Full CRUD, search and upload.

See [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) for field-by-field notes and
working examples, and
[`docs/research/itglue-product-research.md`](docs/research/itglue-product-research.md)
for how the clone maps onto the real product.

---

## Maintenance CLI

```bash
python manage.py stats                # counts, disk use, .md and file tallies
python manage.py verify               # every JSON/Markdown/file readable?
python manage.py reindex              # regenerate data/index.json
python manage.py backup -o vault.tar.gz
python manage.py restore vault.tar.gz # keeps the old data dir aside
python manage.py prune-trash --days 30
python manage.py export-org northwind-traders -o northwind.json
```

---

## Security

Read this part before exposing it to anything.

- **Sign-in page and session cookie.** `/login` sets a signed, HMAC-fingerprinted
  session cookie. HTTP Basic Auth is still accepted on every route for scripts.
  A client that sends *wrong* Basic Auth credentials gets a hard `401` rather
  than a redirect, so automation fails loudly instead of silently.
- **Put it behind TLS.** Basic Auth sends the password on every request, base64
  encoded. Terminate HTTPS in front of it — see
  [`docs/SELF-HOSTING.md`](docs/SELF-HOSTING.md) for Caddy and nginx examples.
- **Bind to localhost** (`127.0.0.1:8080`) and reach it over WireGuard or
  Tailscale rather than opening a port.
- **`DOCS_TRUST_PROXY_AUTH`** is for when a reverse proxy (Authelia,
  oauth2-proxy, Tailscale Serve) already authenticated the user and sets a
  header. When enabled, that header is trusted verbatim — only turn it on if the
  app cannot be reached except through that proxy.
- **Credentials are stored in plaintext** in `passwords/*.json`. That is a
  deliberate trade-off: the vault is meant to be readable by the owner and by
  automation, and encrypting it would break the "just files" property. Treat
  `data/` like `~/.ssh`: `chmod 700`, restricted ownership, encrypted backups.
- **No CSRF tokens, no rate limiting, no upload extension allow-list, no
  multi-tenancy.** Any file type can be uploaded and is served back with its
  own MIME type. That is intentional for an installer/document vault behind a
  single trusted login, but do not put this on the open internet.

---

## Backups

The vault is files. Any of these is a complete backup:

```bash
tar czf itglue-$(date +%F).tar.gz -C /path/to/itglue data
rsync -a --delete /path/to/itglue/data/ /mnt/backup/itglue/
python manage.py backup -o /mnt/backup/itglue-$(date +%F).tar.gz
```

Restore with `python manage.py restore FILE` (it keeps the existing data
directory aside) or by unpacking the archive back into place. Run
`manage.py verify` afterwards.

---

## Project layout

```
app/
  __init__.py      application factory, auth guard, error pages
  config.py        environment-driven settings
  auth.py          HTTP Basic Auth (+ optional session cookie, trusted proxy)
  storage.py       the storage engine: JSON, Markdown, raw files, revisions, trash
  schemas.py       field definitions per collection; drives forms and tables
  views.py         all HTML routes
  api.py           JSON:API mirror
  totp.py          TOTP secrets and QR enrolment
  onboarding.py    first-run welcome flow
  api_compat.py    upstream attribute naming, envelopes and resource map
  markdown_util.py Markdown → sanitised HTML
  filters.py       Jinja filters (dates, sizes, initials, tones)
  templates/       Jinja templates
  static/css       design tokens and components (no framework)
  static/js        command palette, markdown editor, uploads, toasts
seed.py            optional demo vault generator
manage.py          stats / verify / reindex / backup / restore / export
docs/              DESIGN.md, AGENT-GUIDE.md, SELF-HOSTING.md
```

---

## Running

```bash
# development
.venv/bin/python run.py                   # http://127.0.0.1:8080

# production (what the container runs)
.venv/bin/gunicorn -c gunicorn.conf.py 'app:create_app()'
```

Optional, and both safe to run any time:

```bash
.venv/bin/python manage.py stats      # what is in the vault
.venv/bin/python manage.py verify     # every JSON, .md and attachment readable
```

If something already holds port 8080 you will get `Address already in use` —
stop that process first.
