# Documentation `V 1.1.0`

A self-hosted documentation vault for homelabs and small IT shops. Keep every
client's configurations, credentials, runbooks and files in one place — plus the
physical racks they live in and the networks they sit on — with revision history,
an audit trail and a fast search.

Every record is a plain file: JSON for the fields, real Markdown for document
bodies, original bytes for uploads. No database. You — or an AI agent with
`grep` — can read the whole vault without the app running.

> Built from scratch, inspired by the ideas behind commercial MSP documentation
> tools. Not affiliated with or endorsed by any of them.

![Dashboard](docs/screenshots/dashboard.png)

---

## Contents

- [What changed in 1.1.0](#what-changed-in-110)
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

## What changed in 1.1.0

Everything below is in the box; there is nothing to enable.

**Networks, IPAM and racks are now one story.** A Network record and its IPAM
subnet are the same fact seen from two sides — create either and the other
appears. A configuration joins the network its primary IP falls inside, and the
IPAM address row links back to the asset. Racks hold devices, devices hold ports,
ports carry cables **coloured by VLAN**, and every one of those edits stamps a
derived copy onto the configuration so its page can show where it lives and what
is plugged into it. A whole-vault re-sync repairs imported or hand-edited data.

**The rack elevation editor.** Drag a device by its handle to any free U, front or
back, with collision rules the server enforces rather than the browser. Port
squares live inside each device; clicking one starts a cable. VMs and containers
sit inside their host. A full-depth device draws a blocked panel across the other
face so nothing can be dropped into space it physically occupies.

**Linking without modifier keys.** The old Related Items control was a
multi-select that needed Cmd-click to deselect. It is a searchable dialog now:
click a row to toggle, chips above the button carry their own `×`, and confirming
on a record's own page appends rather than replaces.

**Checklists** add many steps in one save and can be ticked straight from the
record page — no edit screen for a checkbox.

**Port counts** are a property you control per device, defaulted from its
configuration and refusing to shrink when a cable still occupies a doomed port.

**Modules** can be switched off per vault or per organization. A disabled section
disappears from the sidebar and its pages 404, but its records are never deleted.

**Passwords** is one section now. The separate "Password vault" listed the same
records across organizations; its reveal/copy controls moved into the Passwords
list, and its one genuinely useful view survives at `/passwords`.

**Settings** gained a Modules tab, was reorganised so Storage reads as three
stacked cards, and popups now frost and blur the page behind them.

**Defaults** for a fresh vault are single organization, single user, every module
on — see [Defaults](#defaults).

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
docker build -t documentation .
docker run -d --name documentation -p 8080:8080 \
  -e DOCS_PASSWORD='change-me-now' \
  -e DOCS_SECRET_KEY="$(head -c 32 /dev/urandom | base64)" \
  -v "$PWD/data:/app/data" \
  documentation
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

**Sign in** — the deployed version is printed in the footer, before you log in.

![Sign in](docs/screenshots/login.png)

**Dashboard** — counts, what is expiring, what changed recently and the vault's
size on disk.

![Dashboard](docs/screenshots/dashboard.png)

**Organizations** — one card per client, with record counts and tags. In
single-organization mode (the default) the vault *is* one organization and this
page drops out of the sidebar.

![Organizations](docs/screenshots/organizations.png)

**Organization overview** — the client's address and contacts, an inventory of
every collection, its expirations and its activity.

![Organization overview](docs/screenshots/org.png)

**Configurations** — every asset with a per-type filter rail.

![Configurations](docs/screenshots/configs.png)

**A single configuration** — its own fields, where it sits in a rack, the cables
leaving it, the guests running on it, attachments, embedded passwords, revision
history and related items.

![Configuration detail](docs/screenshots/config.png)

**Documents** — Markdown runbooks across every organization.

![Documents](docs/screenshots/documents.png)

**A rendered runbook** — real tables, task lists and blockquotes, with its
metadata alongside.

![Document detail](docs/screenshots/document.png)

**Passwords** — every credential with reveal, copy, TOTP badges and a folder rail.

![Passwords](docs/screenshots/vault.png)

**Checklists** — steps you tick in place; the progress bar and revision history
follow along.

![Checklist](docs/screenshots/checklist.png)

**IPAM** — subnets with utilisation, and the address grid inside each one.

![IPAM](docs/screenshots/ipam.png)

![IPAM subnet](docs/screenshots/ipam-subnet.png)

**Rack elevation** — devices in their units, port squares coloured by VLAN, and
cables routed out of the rack face. Front and back are separate views.

![Rack elevation](docs/screenshots/rack.png)

![Rack, back face](docs/screenshots/rack-back.png)

**Search** — one overlay over everything, with the page frosted behind it.

![Search](docs/screenshots/search.png)

**Settings** — branding, appearance, modules, access, networks and storage.

![Settings: branding](docs/screenshots/settings-branding.png)

![Settings: appearance](docs/screenshots/settings-appearance.png)

![Settings: modules](docs/screenshots/settings-modules.png)

![Settings: access](docs/screenshots/settings-access.png)

![Settings: networks and IPAM](docs/screenshots/settings-networks.png)

![Settings: storage](docs/screenshots/settings-storage.png)

**Dark mode**, everywhere. Every page above also exists as `*-dark.png` in
[docs/screenshots](docs/screenshots).

To regenerate them after a UI change, run the capture script against a seeded
instance — it fails loudly if a screen 404s or throws, so a broken page can never
become a screenshot:

```bash
# 1. a demo vault
python seed.py --data /tmp/demo --reset

# 2. serve it
DOCS_DATA_DIR=/tmp/demo python run.py

# 3. capture (needs Playwright; uses the system Chromium)
python3 -m venv /tmp/pw && /tmp/pw/bin/pip install playwright
/tmp/pw/bin/python docs/make-screenshots.py --port 8080
```

`--only rack,checklist` captures a subset; `--chromium /path/to/chrome` points at
a specific binary. The script deletes screenshots it did not just produce, so a
renamed screen cannot leave a stale image behind.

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

  Presets reuse their dark-mode button colours in light mode, so a primary button
  looks the same in both themes. That makes the fills bright, which is why the
  palette emits two different shades of each accent: `--blue-600` / `--orange-500`
  are the *fills*, and `--accent-text` / `--accent-alt-text` are the same hue
  darkened (or lifted, in dark mode) until it clears WCAG AA as text on a card. A
  light teal is a fine button but a 1.9:1 link, so links, tabs and active facets
  use the text shade while buttons keep the fill. Button labels come from
  `--text-inv` / `--alt-text-inv`, picked by measured contrast, because a black
  label on a pale accent and a white one on a deep accent are both required
  depending on the preset.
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

## Networks, IPAM and racks — one story, three views

A subnet and a network used to be two records of the same fact. They are now
**one** — kept in step by `app/netsync.py`, whichever side you edit.

### A network *is* an IPAM subnet

- **Create a subnet** in IPAM and a Network record appears with the same CIDR,
  name, VLAN and gateway, with *Track this network in IPAM* already on. If a
  network with that CIDR was already documented, it is **adopted** rather than
  duplicated.
- **Create a network** and flip the *Track this network in IPAM* switch: the
  subnet is built from its CIDR, the gateway is reserved, and any configuration
  whose primary IP falls inside the range joins the host table.
- **Edit either side** and the other follows. Only the fields that actually
  changed are written, so a save never burns a revision for nothing.
- **Switching IPAM off** keeps the subnet and only clears the link. A documented
  network outlives its address plan; nothing is deleted behind your back.

### A configuration joins a network by its address

Give a configuration a `primary_ip` and it is matched to the most specific
network whose CIDR contains it. It gains `network_id`, `network_name` and
`vlan_id`; the IPAM host row gains `configuration_id` and is promoted off `free`.
That is the join that makes *"what is on this VLAN, where does it sit in the
rack, and what is its address"* one click instead of three.

`Settings → Networks & IPAM → Re-sync network links` re-derives every
cross-reference in every organization, and reports what it changed. Run it after
an import or after editing records by hand on disk.

### Racks, ports and VLAN-coloured cables

`Racks` is a collection like any other — a rack is a record with a height in U,
a location and power notes. What is *inside* it lives beside it:

```
data/organizations/<org>/racks/<id>.json           the rack itself
data/organizations/<org>/racks/<id>.devices.json   placed devices, ports, VMs
data/organizations/<org>/racks/<id>.links.json     cables between ports
```

Open a rack (side rail → **Racks → Elevation**) for the editor: U1 at the
bottom, devices dragged vertically against server-side validation, a
front/back/both face toggle, port squares inside each device (filled with the
cable's VLAN colour when patched), and cables drawn as Bézier curves
**coloured by VLAN** so a switch with a bundle of green cables fanning down to
its servers reads at a glance. VMs, containers and services sit as boxes inside
their host. A switch panel toggles **Smooth** vs **Right-angle** cable routing,
zoom runs 70–130%, and clicking a VLAN chip dims every cable that is not on it.
Every rack page also carries a plain table of its devices and cables, so the
data is never locked behind JavaScript.

Scope is deliberate: this documents **parent connections with VLAN tags**, not a
row per patch lead. A device knows its uplink, its switch, its VLAN and what runs
on it. That answers "how is this connected" without becoming a cable database.

Devices link to configurations (`configuration_id`) and configurations link back
(`rack_id`, `rack_unit`, `rack_face`), so the rack and the asset record are the
same object seen from two sides.

**Agents:** `GET /api/v1/racks/<org>` lists racks with utilisation;
`GET /api/v1/racks/<org>/<rack>` returns the whole elevation — devices, ports,
resolved cables and the VLAN legend — in one document;
`GET /api/v1/networks/<org>/<network>/ipam` joins a network to its subnet,
statistics and the devices on it.

---

## Versioning

The release tag is a single variable at the top of **`run.py`**:

```python
APP_VERSION = "1.1.0"
```

Bump it when you deploy. Everything reads from that one line — `app/config.py`
parses it rather than duplicating it, so the sign-in page, the sidebar foot,
`/healthz` and `GET /api/v1/` can never disagree with the code you actually
checked out.

It is shown in two places:

- the **sign-in page footer** (`Documentation · Self-hosted documentation vault v1.1.0`),
  which matters most because it tells you what is deployed *before* you log in;
- the **foot of the sidebar**, pinned under the nav — in the collapsed rail it
  shrinks to just the number so it never overflows.

`GET /healthz` returns `{"ok": true, "version": "1.1.0", "ephemeral": false}` and
`GET /api/v1/` reports the same value, so monitoring and scripts can pin a
release without scraping HTML.

---

## Rack, cable and guest links stay in step

A rack layout is the physical truth; a configuration is the asset record. Every
rack edit pushes a derived copy onto the configuration it touches, so a
configuration page can say where it lives and what is plugged into it without
walking the vault:

| Rack edit | What the configuration gains |
|---|---|
| Device mounted or moved | `rack_id`, `rack_unit`, `rack_face`, `rack_height`, `rack_label` |
| Device removed | stamps cleared |
| Cable added or removed | `rack_cables` (count), `vlan_ids` (distinct, sorted) |
| VM/container guest added | `rack_host_device`, `rack_host_label` on the guest's config |

The configuration page shows a **Rack position** card with its U, face, a
port-usage bar ("6 of 24 ports used"), every cable leaving it (colour-dotted by
VLAN, with the far end named), the guests running on it, and — when the
configuration *is* a guest — the host it runs on. All of it is derived at render
time, so nothing is stale.

`Settings → Networks & IPAM → Re-sync` repairs the whole chain (network → subnet
→ configuration → rack → cables → guests) in one pass, and reports what changed.

## Port counts

A device's port list is generated from its type when it is mounted, sized from
its configuration's **Port Count** if one is linked (a switch whose config says
16 arrives with 16, not 24). Types with no data ports — cable managers,
blanking panels, UPS — get none, so nothing "lingers".

The rack inspector's **Ports** section changes the count afterwards, with an
option to inherit from the configuration. Shrinking a device refuses if a cable
occupies a port that would disappear, and names the ports in use rather than
silently dropping a patch lead.

---

## Passwords: one section, not two

There used to be **Passwords** (per organization) and **Password vault** (the same
records flattened across organizations) — two sidebar entries, two tables, no way
to tell them apart. There is one section now.

- **Passwords** is the list, with reveal and copy on every row, the 2FA badge and
  folder facets. It is where you work.
- `GET /passwords` keeps the genuinely useful half of the old vault: every
  credential across every organization in one searchable table, for when you know
  the name but not the client.
- `GET /passwords/vault` still exists and **redirects** into the right place, so
  bookmarks and saved links don't break. Nothing links to it as a second section.

Records were never duplicated — both screens read the same files. Only the
navigation and the labelling changed.

## Defaults

A fresh vault ships **single organization, single user, every module on**:

| Setting | Default | Why |
|---|---|---|
| `access.org_scope` | `single` | A self-hosted vault is usually one company; the client tree is noise until you have clients. |
| `access.accounts_enabled` | `false` | One shared password is the least setup. Turning it on is a deliberate decision about who can sign in. |
| `access.allow_self_signup` | `false` | Never on by default — it would let anyone reaching a new instance create their own login. |
| `modules` | `{}` (all on) | Every optional section exists until you switch it off. |

Settings → Access switches the vault shape and accounts; Settings → Modules turns
sections on and off and holds the **Flexible asset types** editor, since defining
content types and choosing sections are the same question: what does this vault
contain?

---

## Turning sections off

Not every vault needs racks, checklists and domain tracking. **Settings →
Modules** switches any optional section on or off; a disabled section disappears
from the sidebar and its pages stop resolving, but **nothing is deleted** — flip
it back and every record returns.

The settings panel sets the **default for every organization**. Any single
organization can pin a section differently on its own record (*Edit → Modules
for this organization*), choosing *Always on*, *Always off* or *Default*. That
is how one client gets racks while the rest of the vault does not.

Configurations and Organizations are always available: a vault with neither
would have nothing to document. Anything not explicitly switched off defaults to
on, so upgrading an existing vault never hides a section by surprise.

## Checklist steps

Steps are edited as a list — add as many as you like and save once, instead of
adding one and re-saving. In the editor, type a step and press <kbd>Enter</kbd> to
add the next; a step typed but not yet added is captured on save too.

On a checklist's own page each step is a live checkbox: ticking it saves
immediately and updates the progress bar in place, so finishing a procedure does
not mean opening the editor. The change still goes through the normal update
path, so it appears in the record's revision history.

---

## Linking records without modifier keys

Every record can be linked to any other — configurations, networks, **IPAM
subnets**, racks, passwords, documents, contacts and more. The old UI was a
multi-select that needed Cmd-click to deselect; it is now a **searchable
picker**:

- chosen items appear as chips above the button, each with its own `×`, so
  removing one is a single plain click;
- the picker searches title, subtitle, IP, folder and type at once, and filters
  by collection with live counts;
- clicking a row toggles it, arrow keys move, Enter toggles, Escape closes;
- confirming on a record's own page **appends** to its links (it can never drop
  what somebody else linked from the other side);
- a link whose target has been deleted renders as a muted "missing" chip rather
  than breaking the page.

Links are one-directional on disk and resolved from both ends at render time, so
a relation can never rot on one side. Inbound links are drawn dashed with a `←`.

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

## Testing

The test suite and the browser sweep are development tools, not part of a
deployment — a released copy has no `tests/` or `tools/` directory. If you are
working on the source, three layers catch different things:

```bash
# 1. behaviour, data integrity and a whole-app route sweep (~100 tests)
python -m pytest tests/ -q

# 2. just the route/template/asset gates
python -m pytest tests/test_app_smoke.py -q

# 3. every screen in a real browser, both themes
python3 -m venv /tmp/pw && /tmp/pw/bin/pip install playwright
python seed.py --data /tmp/sweep --reset
DOCS_DATA_DIR=/tmp/sweep python run.py &          # leave running
/tmp/pw/bin/python tools/browser_sweep.py --port 8080
```

The three layers are deliberately different. `pytest` drives the Flask test
client, so it sees every route but no pixels. The browser sweep is the opposite:
74 real page loads in light and dark, asserting no JS errors, no horizontal
overflow, no control without an accessible name, and no text below the WCAG AA
contrast threshold. It reports `No warnings` on a clean vault.

That split is not academic — the contrast failure it found (`--text-3` at 3.5:1)
was on **every page in the app** and passed every request-level test, because
contrast only exists once something is rendered.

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
  config.py        environment-driven settings; reads APP_VERSION from run.py
  auth.py          HTTP Basic Auth + session cookie + trusted proxy
  storage.py       storage engine: JSON, Markdown, raw files, revisions, trash
  schemas.py       field definitions per collection; drives forms and tables
  views.py         HTML routes, settings, dashboard
  auth_views.py    sign-in / sign-out pages
  api.py           JSON:API mirror
  api_compat.py    upstream attribute naming, envelopes and resource map
  ipam.py          subnets, address rows and scanning
  ipam_views.py    IPAM pages and API
  netsync.py       Network ⇄ IPAM subnet ⇄ configuration synchronisation
  linking.py       cross-record links: refs, resolution, picker payload
  racks.py         racks, mounted devices, ports, cables, VMs, VLAN colours
  rack_views.py    the rack elevation editor, device/cable routes, rack API
  rack_links.py    derived rack/cable/guest copies on the configuration
  network_views.py enable/disable IPAM on a network, push/pull, re-sync
  modules.py       which optional collections an organization uses
  accounts.py      users, roles, scrypt hashes
  settings_store.py branding, palettes, access modes
  totp.py          TOTP secrets and QR enrolment
  onboarding.py    first-run welcome flow
  filters.py       Jinja filters (dates, sizes, initials, tones)
  utils.py         ids, slugs, timestamps, size formatting
  legacy_basic.py  the optional native Basic Auth dialog
  markdown_util.py Markdown → sanitised HTML
  templates/       Jinja templates
  static/css       design tokens, components, racks.css (no framework)
  static/js        palette, editor, uploads, toasts, linkpicker, checklist
run.py             the dev server; APP_VERSION lives here and nowhere else
manage.py          stats / verify / reindex / backup / restore / export-org
seed.py            optional demo vault generator
seed_racks.py      the demo rack layouts seed.py mounts
docs/
  SELF-HOSTING.md      install, TLS, systemd, upgrades, troubleshooting
  AGENT-GUIDE.md       filesystem + API access for scripts and AI agents
  NOTES.md             engineering notes: invariants and how to test them
  make-screenshots.py  regenerate docs/screenshots/ from a seeded instance
  screenshots/         light and dark shots of every main screen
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
