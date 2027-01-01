# Self-hosting guide

Everything you need to run this on your own machine. The app is one Python
process and one folder of files — no database, no Redis, no message queue.

**Contents**

- [Install](#install)
- [Keep it running](#keep-it-running)
- [Put HTTPS in front](#put-https-in-front)
- [Sign in through your SSO](#sign-in-through-your-sso)
- [Back up and restore](#back-up-and-restore)
- [Upgrade](#upgrade)
- [Move the data folder](#move-the-data-folder)
- [When something breaks](#when-something-breaks)

---

## Install

You need Python 3.11+ **or** Docker, about 100 MB of RAM, and disk space for
your files (the demo vault is under 200 KB; real vaults are mostly attachments).

### Docker

```bash
cp .env.example .env
# edit .env: set DOCS_PASSWORD and DOCS_SECRET_KEY
docker compose up -d --build
```

It listens on `127.0.0.1:8080` only. `./data` is mounted at `/data`, so backing
up that one folder backs up everything.

### Plain Python

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

export DOCS_USER=admin
export DOCS_PASSWORD='pick-something-long'
export DOCS_SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')"

.venv/bin/python run.py          # http://0.0.0.0:8080
```

Generate the secret with
`python3 -c "import secrets;print(secrets.token_urlsafe(48))"`. Keep it: changing
it signs everybody out.

### Which boxes this runs on

- **Proxmox / LXC:** 1 vCPU and 512 MB RAM is plenty. Privileged or unprivileged
  both work — nothing here needs special capabilities.
- **Raspberry Pi:** use a 64-bit OS. All the dependencies install from wheels.
- **Any VPS:** fine, but read [Put HTTPS in front](#put-https-in-front) first.
- Keep `data/` on the host (a bind mount) rather than inside the container, so
  snapshots and backups are a normal file operation.

---

## Keep it running

The app does not daemonise itself. Use `systemd` (or your container platform) so
it comes back after a reboot or a crash.

```ini
# /etc/systemd/system/documentation.service
[Unit]
Description=Documentation
After=network.target

[Service]
Type=simple
User=documentation
Group=documentation
WorkingDirectory=/opt/documentation
EnvironmentFile=/etc/documentation.env
ExecStart=/opt/documentation/.venv/bin/python3 run.py
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/var/lib/documentation
UMask=0077

[Install]
WantedBy=multi-user.target
```

`/etc/documentation.env` holds the settings and nothing else:

```dotenv
DOCS_USER=admin
DOCS_PASSWORD=…
DOCS_SECRET_KEY=…
DOCS_DATA_DIR=/var/lib/documentation
```

```bash
sudo install -d -o documentation -g documentation -m 0700 /var/lib/documentation
sudo chown root:documentation /etc/documentation.env
sudo chmod 640 /etc/documentation.env
sudo systemctl daemon-reload && sudo systemctl enable --now documentation
```

`systemctl status documentation` and `journalctl -u documentation -f` are your
friends.

---

## Put HTTPS in front

Your password and every credential in the vault cross the wire, so do not skip
this. Both examples assume the app stays on `127.0.0.1:8080`.

### Caddy — automatic certificates

```caddyfile
documentation.example.com {
    encode zstd gzip
    request_body {
        max_size 512MB            # match DOCS_MAX_UPLOAD_MB
    }
    reverse_proxy 127.0.0.1:8080
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options nosniff
        Referrer-Policy same-origin
    }
}
```

Point an A/AAAA record at the box, open ports 80 and 443, done. On a LAN with no
public DNS, use Caddy's own CA instead:

```caddyfile
https://documentation.lan {
    tls internal
    reverse_proxy 127.0.0.1:8080
}
```

### nginx

```nginx
server {
    listen 443 ssl http2;
    server_name documentation.example.com;

    ssl_certificate     /etc/letsencrypt/live/documentation.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/documentation.example.com/privkey.pem;

    client_max_body_size 512m;      # match DOCS_MAX_UPLOAD_MB

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options nosniff always;

    location / {
        proxy_pass         http://127.0.0.1:8080;
        proxy_set_header   Host              $host;
        proxy_set_header   X-Real-IP         $remote_addr;
        proxy_set_header   X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;

        proxy_request_buffering off;   # stream large uploads straight through
        proxy_read_timeout 300s;
    }
}

server {
    listen 80;
    server_name documentation.example.com;
    return 301 https://$host$request_uri;
}
```

**Uploads failing at about 1 MB?** That is `client_max_body_size`, not the app.

### No public DNS at all

Bind the app to `127.0.0.1`, then reach it over Tailscale or WireGuard:

```bash
tailscale serve --bg 8080
```

Leave sign-in on. Tailscale already proves who you are; the app does not need to
know.

---

## Sign in through your SSO

If Authelia, Authentik, oauth2-proxy or a similar gateway already authenticates
people, you can let it pass the username through and skip the password prompt:

```dotenv
DOCS_TRUST_PROXY_AUTH=true
DOCS_TRUST_PROXY_AUTH_HEADER=X-Forwarded-User
```

The named header is trusted **verbatim** as the username. It only shows up in the
activity log — there is still one account underneath.

> **Only do this if the app cannot be reached except through that proxy.** If the
> port is exposed, anyone can forge the header and walk in.

For oauth2-proxy or Authelia, put the app on a private Docker network with no
published ports and proxy from the auth gateway. That is the whole trick.

---

## Back up and restore

The vault is a folder of files, so every ordinary tool works:

```bash
# app-aware, and keeps the old data aside on restore
python manage.py backup -o /backup/documentation-$(date +%F).tar.gz

# or just tar it
tar czf /backup/documentation-$(date +%F).tar.gz -C /opt/documentation data

# or mirror it
rsync -a --delete /opt/documentation/data/ /mnt/nas/documentation/

# documents are text, so git is unusually well suited
cd /opt/documentation/data && git add -A && git commit -m "nightly snapshot"
```

Restoring:

```bash
python manage.py restore /backup/documentation-2026-12-01.tar.gz
python manage.py verify
```

`restore` renames the current `data/` to `data-before-restore-<timestamp>` first,
so a bad restore is recoverable. **Back up before every upgrade.**

---

## Upgrade

```bash
cd /opt/documentation
git pull
.venv/bin/pip install -r requirements.txt
sudo systemctl restart documentation
python manage.py verify && python manage.py reindex
```

Docker:

```bash
git pull
docker compose build --pull
docker compose up -d
docker compose exec itglue python manage.py verify
```

There are no migrations. The on-disk format only ever gains fields, so existing
records simply show the new ones as empty.

---

## Upgrading to 1.1.0

1.1.0 is a **drop-in replacement**. There is no migration script and nothing to
convert; every new field is additive and defaults to something sensible.

```bash
# 1. back up first — it is one file and takes seconds
python manage.py backup -o ~/documentation-$(date +%F).tar.gz

# 2. deploy the new code and restart
git pull && .venv/bin/pip install -r requirements.txt
sudo systemctl restart documentation

# 3. check it landed
curl -s http://127.0.0.1:8080/healthz      # {"ok":true,"version":"1.1.0"}
```

Then, **once**, open **Settings → Networks & IPAM → Re-sync network links**. This
is the only step an existing vault needs. The app derives its cross-references
lazily — it never mass-writes your vault on boot — so after an upgrade your
existing configurations will not yet be joined to their networks, racks or
cables until this runs. It is idempotent: run it again and it changes nothing.

What it does, per organization:

- creates a Network record for any IPAM subnet that lacks one (and adopts an
  existing network with a matching CIDR rather than making a duplicate)
- builds a subnet for any network that has *Track in IPAM* on but no subnet yet
- links every configuration whose `primary_ip` falls inside a network's CIDR
- re-derives the rack, cable and guest stamps on those configurations

### What changed for existing installs

**Defaults are different, and only apply to a *new* vault.** The shipped defaults
are now single-organization, single-user, all modules on. An existing
`data/settings.json` keeps whatever it already has — an upgrade will not silently
change your access mode. To switch a multi-org vault to the new shape, use
**Settings → Access**.

**Nothing was removed.** The old `/passwords/vault` URL still resolves; it now
redirects into the Passwords section, which absorbed its reveal/copy controls. Old
bookmarks keep working.

**Two new collections exist** (`racks`, and `subnets` moved alongside `networks`).
They are created inside each existing organization folder the first time it is
written to, so there is nothing to pre-create.

### Rolling back

The vault is forward-compatible but not backward-compatible: a 1.0 build will
ignore the new fields rather than break, so a rollback loses only the 1.1-specific
values (rack positions, cable records, network links). If you need to keep them,
restore the backup taken in step 1.

---

## Move the data folder

1. Stop the app.
2. `rsync -a /old/data/ /new/data/` — keep the permissions.
3. Point `DOCS_DATA_DIR` at the new path, or remount the volume.
4. Start the app, then run `python manage.py verify` and
   `python manage.py reindex`.

Ownership is the only thing that does not travel by itself: whatever user runs
the app must be able to read and write every file in there.

---

## When something breaks

**It keeps asking for the password.**
Check `DOCS_SESSION=true` (the default), so a signed cookie keeps you signed in,
and make sure nothing in front is stripping `Set-Cookie`. Behind a proxy, set
`X-Forwarded-Proto https` so the cookie is marked secure.

**A script gets `401` but the browser works.**
Use `curl -u "$DOCS_USER:$DOCS_PASSWORD"` — the colon form. A password
containing `:` is fine; one containing a newline is not.

**`Permission denied` writing to the data folder.**
The container runs as uid 1000, so `sudo chown -R 1000:1000 ./data`. On a plain
install, run it as a user that owns the folder. Then
`python manage.py verify`.

**Uploads fail or truncate.**
Check, in order: `DOCS_MAX_UPLOAD_MB`, `client_max_body_size` (nginx),
`request_body max_size` (Caddy), then the proxy's own read timeout for slow
links. The app returns `413` when its own limit is hit.

**Search misses a record I edited on disk.**
The index is a cache. Run `python manage.py reindex`, or press *Reindex* on the
dashboard.

**An attachment says "File missing on disk".**
The metadata exists but the bytes are gone — usually a half-finished restore.
`python manage.py verify` lists every affected record.

**A record 404s after I renamed a file by hand.**
IDs are file names. Renaming `cfg_….json` breaks every `related_ids` entry and
bookmark pointing at it. Rename through the UI instead.

**It gets slow with thousands of files.**
List views read folder listings rather than a database. A few thousand records is
fine; beyond that, keep `data/index.json` warm (it is rewritten on every write).

**Port 8080 is already taken.**
`Address already in use`. Stop whatever holds it, or set `DOCS_PORT`.
