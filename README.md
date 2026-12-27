# Documentation

A self-hosted documentation vault for homelabs and small IT shops. Keep every
client's configurations, credentials, runbooks and files in one place, with
revision history, an audit trail and a fast search.

Every record is a plain file: JSON for the fields, real Markdown for document
bodies, original bytes for uploads. No database. You — or an AI agent with
`grep` — can read the whole vault without the app running.

> Built from scratch, inspired by the ideas behind commercial MSP documentation
> tools. Not affiliated with or endorsed by any of them.

![Dashboard](docs/screenshots/dashboard.png)

---

## Contents

- [What you get](#what-you-get)
- [Quick start](#quick-start)
- [Screens](#screens)
- [Configuration](#configuration)
- [Data on disk](#data-on-disk)
- [IPAM](#ipam)
- [The API](#the-api)
- [Maintenance CLI](#maintenance-cli)
- [Security](#security)
- [Backups](#backups)
- [Project layout](#project-layout)
- [Running](#running)

---

## What you get

**Records.** Each organization folder holds any of these:

| Collection | What it is |
| --- | --- |
| Configurations | Assets: servers, firewalls, workstations, NAS, VMs, cloud services, applications. 15 types, each with its own fields, plus serials, IPs, warranty and licence dates. |
| Passwords | Credential vault with folders, usernames, passwords, login URLs, **TOTP** secrets (with a QR enrolment flow) and Markdown notes. |
| Documents | Markdown in folders, with a formatting toolbar, live preview, full-text search over the body, and a revision on every save. |
| Files | Attachments and installers of **any** type, stored byte-for-byte with size, MIME type and extension. |
| Contacts | The people at a client: title, department, email, phone, mobile, primary flag. |
| Locations | Sites and addresses. |
| Domains | Registrar, registration and expiry dates, DNS provider, nameservers, auto-renew. |
| SSL Certificates | Common name, issuer, validity window, SANs. |
| Flexible Assets | Your own record types — define the fields once, use them everywhere. |
| Networks | Subnets, gateways, VLANs, DHCP ranges. |
| Vendors | Suppliers with account numbers, support contacts, contract expiry. |
| Websites | Hosted sites, CMS, admin URL, hosting provider. |
| Checklists | Repeatable procedures with tickable steps. |
| IPAM | Subnets and addresses: utilisation, scanning, per-address notes, and one-click promotion of a device into a Configuration. |

**Around the records.**

- **Expirations dashboard** — domains, certificates, warranties, licences and
  contracts, colour-coded by urgency (expired / 30 days / 90 days).
- **Related items** — link any record to any other; the link shows on both sides.
- **Revision history** — every update snapshots the previous state (documents
  snapshot their Markdown too) and can be restored.
- **Activity log** — append-only JSONL of every create, update, delete and
  download, filterable per organization.
- **Trash** — deletions move to `data/trash/`; nothing is purged automatically.
- **Search** — press `/` or `⌘K` anywhere for a command palette over record names,
  document bodies, usernames and file names.
- **Per-organization export** — one click to a self-describing JSON bundle.
- **Light and dark themes**, and five colour presets (or your own).
- **IT Glue API compatibility** — speaks the same JSON:API envelopes and
  kebab-case attributes, so existing scripts can be pointed at this vault.

---

## Quick start

### Docker

```bash
cp .env.example .env
# edit .env: set DOCS_PASSWORD and DOCS_SECRET_KEY
docker compose up -d --build
```

Open <http://127.0.0.1:8080>.

### Plain Python

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

export DOCS_USER=admin
export DOCS_PASSWORD='change-me-now'
export DOCS_SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"

.venv/bin/python run.py            # http://0.0.0.0:8080
```

That is what the container runs too (`CMD ["python3", "run.py"]`). There is no
separate web server to install or configure, and no migrations to run.

`run.py` serves the app with Flask's built-in server (threaded, no reverse proxy
features of its own). That is fine behind a TLS proxy on a trusted network; for
TLS, `systemd`, backups and the rest, see
**[docs/SELF-HOSTING.md](docs/SELF-HOSTING.md)**.

### First run

There is **no data in the repository**. On first start the app creates an empty
vault in `data/` (just `index.json` and `activity.jsonl`) and sends you to a
welcome page that creates your first organization. Nothing is seeded, nothing is
demo content, and there is nothing to clean up. Delete `data/` for that clean
state again.

### Optional: demo content

Screenshots and demos are easier with something in the vault:

```bash
PYTHONPATH=. .venv/bin/python seed.py --reset                     # into ./data
PYTHONPATH=. .venv/bin/python seed.py --data /tmp/demo --reset    # somewhere else
```

Three organizations, 14 configurations, 10 credentials, 8 long-form runbooks,
three IPAM subnets, expiring domains and certificates, flexible assets and real
attachment files. Deterministic, so demos and screenshots are repeatable.
`rm -rf data` gets you back to a clean install.

---

## Screens

**Dashboard** — counts, the client list, what is expiring and what changed
recently.

![Dashboard](docs/screenshots/dashboard.png)

**Organizations** — one card per client, with record counts and tags.

![Organizations](docs/screenshots/organizations.png)

**Organization overview** — the client's address and contacts, an inventory of
every collection, its expirations and its activity.

![Organization overview](docs/screenshots/org.png)

**Configurations** — every asset with a per-type filter rail.

![Configurations](docs/screenshots/configs.png)

**A single configuration** — its own fields, attachments, embedded passwords,
revision history and related items.

![Configuration detail](docs/screenshots/config.png)

**Documents** — Markdown runbooks across every organization.

![Documents](docs/screenshots/documents.png)

**A rendered runbook** — real tables, task lists and blockquotes, with its
metadata alongside.

![Document detail](docs/screenshots/document.png)

**Password vault** — every credential grouped by folder, with reveal, copy and
TOTP codes.

![Password vault](docs/screenshots/vault.png)

**IPAM** — subnets with utilisation, and the address grid inside each one.

![IPAM](docs/screenshots/ipam.png)

**Settings** — branding, appearance, access and storage.

![Settings: branding](docs/screenshots/settings-branding.png)

![Settings: appearance](docs/screenshots/settings-appearance.png)

![Settings: access](docs/screenshots/settings-access.png)

**Dark mode**, everywhere. Every page above also exists as `*-dark.png` in
[docs/screenshots](docs/screenshots), and the sign-in page is
[login.png](docs/screenshots/login.png).

To regenerate them after a UI change, see
[docs/make-screenshots.py](docs/make-screenshots.py) — it drives a real browser
against a seeded instance:

```bash
.venv/bin/pip install playwright
.venv/bin/python docs/make-screenshots.py            # light
.venv/bin/python docs/make-screenshots.py --theme dark
```

---

## Configuration

All settings are environment variables. Anything set in **Settings** is stored in
`data/settings.json` and wins over the environment.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DOCS_USER` | `admin` | Administrator username (also the break-glass account). |
| `DOCS_PASSWORD` | `changeme` | Administrator password. **Change this.** |
| `DOCS_AUTH_MODE` | `login` | `login` = themed sign-in page at `/login`. `basic` = the native HTTP Basic dialog. Basic Auth works on every route either way, so scripts are unaffected. |
| `DOCS_SESSION_DAYS` | `30` | How long "keep me signed in" lasts. |
| `DOCS_SECRET_KEY` | dev placeholder | Signs the session cookie. Set a random value. |
| `DOCS_DATA_DIR` | `./data` | Where the vault lives. |
| `DOCS_MAX_UPLOAD_MB` | `512` | Upload ceiling in MB. |
| `DOCS_PAGE_SIZE` | `25` | Rows per page in lists. |
| `DOCS_THEME` | `light` | Default theme (`light` or `dark`). |
| `DOCS_HOST` / `DOCS_PORT` | `0.0.0.0` / `8080` | Where `run.py` listens. |
| `DOCS_DEBUG` | `0` | `1` turns on Flask's debug reloader — development only. |
| `DOCS_TRUST_PROXY_AUTH` | `false` | Trust a proxy's auth header instead of a password. See [Security](#security). |
| `DOCS_TRUST_PROXY_AUTH_HEADER` | `X-Forwarded-User` | Which header to read. |
| `APP_NAME` | `Documentation` | Name shown in the UI (overridden by Settings). |

### Branding, themes and access

Set from **Settings**, stored in `data/settings.json`:

- **Branding** — application name (sidebar, page titles, favicon, sign-in page),
  tagline, logo initials, badge shape, and an uploaded logo
  (PNG/JPEG/WEBP/GIF/SVG, ≤1 MB) at `data/instance/logo.*`.
- **Colour ways** — five presets plus a custom editor. You pick six seed colours
  per mode and everything else (hover tints, borders, badge backgrounds,
  readable text on the accent, shadows) is derived for light *and* dark. Served
  as a generated stylesheet at `/static/instance/palette.css`, so the app and the
  sign-in page share one source of truth.
- **Organization structure** — *multi-organization* (default) documents many
  clients with a per-client tree in the sidebar. *Single organization* makes one
  organization the whole vault for a homelab or single business: the
  Organizations page and client tree disappear and the sidebar shows the
  collections directly. Switching changes only what is shown — nothing moves or
  is deleted.
- **Accounts** are a separate switch. Off (default) means one shared login and a
  password-only sign-in page. On adds accounts in `data/users.json` with a scrypt
  hash, a role (admin / editor / viewer) and optional per-organization access.
  The environment account always works, so you cannot lock yourself out.
- **Your own password** — avatar menu → *Change password*. Stored as a scrypt
  hash in `data/settings.json`, which takes precedence over `DOCS_PASSWORD`, and
  signs out every other browser.

---

## Data on disk

```
data/
  settings.json                     branding, palette, access mode
  users.json                        only when accounts are enabled (scrypt)
  instance/logo.png                 uploaded logo
  index.json                        flat cache of every record
  activity.jsonl                    append-only audit log
  flexible_asset_types/<type-id>.json
  organizations/<org-id>/
    organization.json
    configurations/<id>.json
    contacts/<id>.json
    locations/<id>.json
    passwords/<id>.json
    domains/<id>.json
    ssl_certificates/<id>.json
    flexible_assets/<id>.json
    documents/<id>.json             metadata
    documents/<id>.md               the body, real Markdown
    attachments/<id>.json           metadata: filename, stored_name, size, mime_type, extension
    attachments/files/<id>__<original-name>    exact original bytes
    networks/<id>.json
    vendors/<id>.json
    websites/<id>.json
    checklists/<id>.json
    subnets/<id>.json               IPAM subnet
    subnets/<id>.hosts.json         one row per address
    revisions/<collection>/<id>/<timestamp>.json   (+ .md for documents)
  trash/<timestamp>-<collection>-<id>/
```

A configuration looks like this:

```json
{
  "id": "cfg_nw_dc01",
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

And a document body is a file any editor can open:

```markdown
# Backup & Restore Procedure — Northwind Traders

## 1. Scope
Covers Veeam B&R 12 on **NW-BKP01** …

| Job | Source | Target | Retention |
| --- | --- | --- | --- |
| NW-Nightly-VMs | vSphere cluster | NAS-01 | 30 days |
```

**What that buys you:** `rsync`, `tar`, `git` and `grep` all work on the vault;
an LLM can be pointed straight at the folder; and if you edit files by hand you
only need to rebuild the index (`manage.py reindex`, or the button in Settings).

---

## IPAM

Network address management lives at **/ipam**, and inside an organization from
the sidebar or the Networks tab.

**Subnets.** Give it a CIDR and IPAM creates a row for every usable address (up
to a /20). A gateway and DNS servers given at creation are marked automatically.
Each subnet is one JSON file plus one hosts file:

```
data/organizations/<org>/subnets/<id>.json         network, name, vlan, gateway, dns
data/organizations/<org>/subnets/<id>.hosts.json   every address in the range
```

**Scanning.** A scan probes a short list of service ports on each address
(`80, 443, 22, 445, 8080, 8443, 3389, 53`) and only falls back to ICMP where
nothing answers, because most firewalls and appliances drop ping. Addresses that
answer become `device`; one that misses three consecutive scans becomes
`offline`. Connections use `socket.create_connection` — no shell is ever
involved. Only scan networks you are responsible for.

**Promotion to a Configuration.** Any address that is not free can become a
configuration in the same organization in one click. IP, hostname, MAC, vendor
and model are carried across, the Configuration Type is inferred from the ports
and hostname, the record is tagged `ipam`, and a `related_ids` link ties it to
the subnet. Promoting twice returns the existing configuration rather than
making a duplicate.

**Statuses:** `free`, `device`, `vm`, `container`, `reserved`, `gateway`, `dns`,
`dhcp`, `static`, `offline`.

**Agents:** `GET /api/v1/ipam` summarises every organization;
`GET /api/v1/ipam/<org>/<subnet>` returns one subnet, its stats and all hosts.

---

## The API

A JSON:API-flavoured REST mirror of everything, with the same authentication.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/` | Index of resources and conventions. |
| `GET /api/v1/schema` | Every collection, every field, plus the storage layout. |
| `GET /api/v1/openapi.json` | OpenAPI 3 stub. |
| `GET/POST /api/v1/{resource}` | List / create. |
| `GET/PATCH/DELETE /api/v1/{resource}/{id}` | Show / update / delete. |
| `POST /api/v1/attachments/upload` | Multipart upload (`organization_id`, `file`). |
| `GET /api/v1/attachments/{id}/download` | Exact bytes, original filename. |
| `GET /api/v1/search?q=` | Search records and document bodies. |
| `GET /api/v1/expirations?within_days=90` | Upcoming expirations. |

Resources: `organizations`, `configurations`, `contacts`, `locations`,
`passwords`, `domains`, `ssl-certificates`, `flexible-assets`,
`flexible-asset-types`, `documents`, `attachments`, `networks`, `vendors`,
`websites`, `checklists`.

```bash
# -g matters: without it curl reads the [] in page[size] as a glob pattern and
# sends an empty request instead of failing loudly.
curl -g -u "$DOCS_USER:$DOCS_PASSWORD" \
  'http://localhost:8080/api/v1/configurations?organization_id=northwind-traders&page[size]=10&sort=name'

curl -u "$DOCS_USER:$DOCS_PASSWORD" -X POST \
  -H 'Content-Type: application/json' \
  -d '{"data":{"attributes":{"organization_id":"northwind-traders","name":"NW-DC03","configuration_type":"Server"}}}' \
  http://localhost:8080/api/v1/configurations

curl -u "$DOCS_USER:$DOCS_PASSWORD" -F organization_id=northwind-traders \
  -F file=@./installer.exe http://localhost:8080/api/v1/attachments/upload
```

Paging is `page[number]` + `page[size]` (also accepts `page` / `page_size`),
filtering is `filter[field]=value`, sorting is `sort=field` or `sort=-field`.

> **Quoting note:** URLs containing `[` and `]` need `curl -g` (glob off) or
> `--globoff`, otherwise curl treats the brackets as a pattern and sends an empty
> request without complaining.

**Agents and scripts:** [docs/AGENT-GUIDE.md](docs/AGENT-GUIDE.md) has the
filesystem layout, working `jq`/`curl` recipes and field-by-field notes.

### IT Glue API compatibility

Ask for the upstream shape and you get kebab-case attributes with upstream
pagination links:

```bash
curl -sg -u "$DOCS_USER:$DOCS_PASSWORD" \
  -H 'Accept: application/vnd.api+json' \
  "$DOCS_URL/api/v1/configurations?page[number]=1&page[size]=50" | jq
# or, equivalently:
curl -s -u "$DOCS_USER:$DOCS_PASSWORD" \
  "$DOCS_URL/api/v1/configurations?format=itglue" | jq
```

Incoming payloads are translated too, so a script written against IT Glue can
create records here unchanged. The reference lists scripts populate dropdowns
from (`configuration-types`, `configuration-statuses`, `password-folders`,
`document-folders`) are available read-only.

`GET /api/v1/itglue` lists exactly which upstream resources are implemented and
which are not (`users`, `groups`, `exports`, `user-metrics`, PSA-related and so
on). Three differences to know: ids are strings here, filtering is substring
rather than exact-match, and there is no PSA/RMM sync.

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

Read this before exposing it to anything.

- **Put it behind TLS.** Credentials are sent on every request, base64 encoded.
  Terminate HTTPS in front — [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md) has
  Caddy and nginx examples.
- **Bind to localhost** (`127.0.0.1:8080`) and reach it over WireGuard or
  Tailscale rather than opening a port.
- **`DOCS_TRUST_PROXY_AUTH`** is for when a reverse proxy (Authelia,
  oauth2-proxy, Tailscale Serve) has already authenticated the user and sets a
  header. That header is then trusted **verbatim**, so only enable it if the app
  cannot be reached except through that proxy.
- **Credentials are stored in plaintext** in `passwords/*.json`. That is the
  deliberate trade-off for keeping the vault readable by you and by automation;
  encrypting it would break the "just files" property. Treat `data/` like
  `~/.ssh`: `chmod 700`, restricted ownership, encrypted backups.
- **No CSRF tokens, no rate limiting, no upload allow-list, no multi-tenancy.**
  Any file type can be uploaded and is served back with its own MIME type. That
  is intentional for an installer/document vault behind one trusted login — but
  do not put this on the open internet.

---

## Backups

The vault is files, so any of these is a complete backup:

```bash
tar czf itglue-$(date +%F).tar.gz -C /path/to/itglue data
rsync -a --delete /path/to/itglue/data/ /mnt/backup/itglue/
python manage.py backup -o /mnt/backup/itglue-$(date +%F).tar.gz
```

Restore with `python manage.py restore FILE` (it keeps the existing data folder
aside) or by unpacking the archive back into place, then run `manage.py verify`.

---

## Project layout

```
app/
  __init__.py      application factory, auth guard, error pages
  config.py        environment-driven settings
  auth.py          HTTP Basic Auth + session cookie + trusted proxy
  storage.py       storage engine: JSON, Markdown, raw files, revisions, trash
  schemas.py       field definitions per collection; drives forms and tables
  views.py         all HTML routes
  auth_views.py    sign-in / sign-out pages
  api.py           JSON:API mirror
  api_compat.py    upstream attribute naming, envelopes and resource map
  ipam.py          subnets, address rows and scanning
  ipam_views.py    IPAM pages and API
  accounts.py      users, roles, scrypt hashes
  settings_store.py branding, palettes, access modes
  totp.py          TOTP secrets and QR enrolment
  onboarding.py    first-run welcome flow
  filters.py       Jinja filters (dates, sizes, initials, tones)
  utils.py         ids, slugs, timestamps
  legacy_basic.py  the optional native Basic Auth dialog
  markdown_util.py Markdown → sanitised HTML
  templates/       Jinja templates
  static/css       design tokens and components (no framework)
  static/js        command palette, editor, uploads, toasts
seed.py            optional demo vault generator
manage.py          stats / verify / reindex / backup / restore / export
docs/
  SELF-HOSTING.md  install, TLS, systemd, backups, troubleshooting
  AGENT-GUIDE.md   filesystem + API access for scripts and AI agents
  make-screenshots.py   regenerate docs/screenshots/ from a seeded instance
  screenshots/     light and dark shots of every main screen
  DESIGN-REFRESH.md     proposed visual refresh (not implemented)
  design-review/        render/contrast scripts behind that proposal
```

---

## Running

```bash
python3 run.py       # http://0.0.0.0:8080, or DOCS_PORT
```

The same command runs in development and in the container. Set `DOCS_HOST`,
`DOCS_PORT` and `DOCS_DEBUG=1` in the environment to change it. For anything
beyond a trusted LAN, put a reverse proxy in front for TLS and a process
supervisor behind it so it restarts on boot — both are covered in
[docs/SELF-HOSTING.md](docs/SELF-HOSTING.md).

If something already holds port 8080 you will get `Address already in use`; stop
that process first or pick another port.
