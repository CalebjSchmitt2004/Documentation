# Self-hosting guide

Practical notes for running this on your own hardware. The app is a single
Python process with a data directory — there is no database, no message queue,
no Redis.

- [Where to run it](#where-to-run-it)
- [Reverse proxy with TLS](#reverse-proxy-with-tls)
- [Behind SSO (Authelia / oauth2-proxy / Tailscale)](#behind-sso)
- [Backup and restore](#backup-and-restore)
- [Upgrading](#upgrading)
- [Moving the data directory](#moving-the-data-directory)
- [Troubleshooting](#troubleshooting)

---

## Where to run it

**Requirements:** Python 3.11+ (or Docker), ~100 MB RAM, and space for your
files. The demo vault is under 200 KB; real vaults are dominated by attachments.

### Docker Compose (recommended)

```bash
cp .env.example .env
# set DOCS_PASSWORD and DOCS_SECRET_KEY
docker compose up -d --build
docker compose logs -f
```

`docker-compose.yml` binds `127.0.0.1:8080` only. The `./data` directory is
mounted at `/data`; back that up and you have backed up everything.

### Plain Python with systemd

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
ExecStart=/opt/documentation/.venv/bin/gunicorn -c gunicorn.conf.py 'app:create_app()'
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

```bash
sudo install -d -o documentation -g documentation -m 0700 /var/lib/documentation
sudo systemctl daemon-reload && sudo systemctl enable --now documentation
```

`/etc/documentation.env` holds `DOCS_USER`, `DOCS_PASSWORD`, `DOCS_SECRET_KEY`
and `DOCS_DATA_DIR=/var/lib/documentation`. Make it readable only by root and the
service user: `sudo chown root:documentation /etc/documentation.env && sudo chmod 640 /etc/documentation.env`.

### Proxmox / LXC / Raspberry Pi

- An LXC container with 1 vCPU and 512 MB RAM is plenty. Use a **privileged or
  unprivileged** container — nothing here needs special capabilities.
- On a Pi, run it under a 64-bit OS; `qrcode[pil]` and `markdown` install fine
  from wheels.
- Keep the data directory on the host (bind mount) rather than inside the
  container so snapshots and backups are trivial.

---

## Reverse proxy with TLS

Basic Auth sends credentials on every request. **Always terminate TLS in front
of the app.**

### Caddy (easiest — automatic certificates)

```caddyfile
documentation.example.com {
    encode zstd gzip
    request_body {
        max_size 512MB
    }
    reverse_proxy 127.0.0.1:8080 {
        header_up X-Forwarded-For {remote_host}
    }
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options nosniff
        Referrer-Policy same-origin
    }
}
```

Point an A/AAAA record at the host, open 80 and 443, done. If you are on a
private network with no public DNS, use Caddy's internal CA:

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

**If uploads fail at ~1 MB** it is almost always `client_max_body_size` in
nginx, not the app.

---

## Behind SSO

If you already run Authelia, Authentik, oauth2-proxy or Tailscale, you can let
the proxy authenticate and skip the Basic Auth dialog:

```dotenv
DOCS_TRUST_PROXY_AUTH=true
DOCS_TRUST_PROXY_AUTH_HEADER=X-Forwarded-User
```

The named header is then trusted **verbatim** as the username (it only shows up
in the activity log — there is a single account either way).

**Only do this if the app cannot be reached except through the proxy.** If the
container port is exposed, anyone can forge the header.

- *Tailscale*: bind the app to `127.0.0.1`, run `tailscale serve --bg 8080`, and
  leave Basic Auth on. Tailscale's own identity is enough; you do not need the
  header mode.
- *oauth2-proxy / Authelia*: keep the app on a private Docker network with no
  published ports and proxy from the auth gateway.

---

## Backup and restore

The vault is a directory of files. Any of these is a complete backup:

```bash
# tarball, app-aware (keeps the old data aside on restore)
python manage.py backup -o /backup/documentation-$(date +%F).tar.gz

# plain tar of the data dir
tar czf /backup/documentation-$(date +%F).tar.gz -C /opt/documentation data

# incremental mirror
rsync -a --delete /opt/documentation/data/ /mnt/nas/documentation/

# versioned (documents are text, so git is unusually well suited)
cd /opt/documentation/data && git add -A && git commit -m "nightly snapshot"
```

Restore:

```bash
python manage.py restore /backup/documentation-2026-12-01.tar.gz
python manage.py verify          # every JSON, .md and attachment readable
```

`restore` moves the current `data/` to `data-before-restore-<timestamp>` first,
so a bad restore is recoverable.

**Back up before upgrading**, always.

---

## Upgrading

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
docker compose exec documentation python manage.py verify
```

There are no migrations — the on-disk schema is additive. New fields simply
appear as empty values on existing records.

---

## Moving the data directory

1. Stop the app.
2. `rsync -a /old/data/ /new/data/` (preserve permissions).
3. Point `DOCS_DATA_DIR` at the new path (or remount the volume).
4. Start the app, then `python manage.py verify` and `python manage.py reindex`.

The only thing that is not portable is file ownership: the process user must be
able to read and write every file under the data directory. `chown -R` as needed.

---

## Troubleshooting

**The browser keeps asking for the password.**
The browser only remembers Basic Auth per origin. Check that
`DOCS_SESSION=true` (the default) so a signed cookie keeps you logged in, and
that the site is not behind something stripping `Set-Cookie`. Behind a proxy,
make sure `X-Forwarded-Proto https` is set so the cookie is treated as secure.

**`401` in a script but the same credentials work in the browser.**
Use `curl -u "$DOCS_USER:$DOCS_PASSWORD"` — the colon form. A password
containing `:` is fine; one containing a newline is not.

**`Permission denied` writing to the data directory.**
The container runs as uid 1000. `sudo chown -R 1000:1000 ./data`, or run the
plain-Python install as a user that owns the directory. Then
`python manage.py verify`.

**Uploads fail or truncate.**
Check, in order: `DOCS_MAX_UPLOAD_MB` (app), `client_max_body_size` (nginx),
`request_body max_size` (Caddy), `GUNICORN_TIMEOUT` for very slow links. The app
returns `413` when its own limit is hit.

**Search misses records I edited on disk.**
The index is a cache. Run `python manage.py reindex` or press *Reindex* on the
dashboard.

**Attachment says "File missing on disk".**
The metadata JSON exists but the bytes are gone — usually a partial restore.
`python manage.py verify` lists every affected record so you can restore the
right file from backup.

**A record 404s after renaming a file by hand.**
IDs are the file names. Renaming `cfg_….json` breaks every `related_ids` entry
and bookmark pointing at it. Rename the record through the UI instead.

**Everything is slow with thousands of files.**
List views read directory listings rather than a database. A few thousand
records is fine; beyond that, keep `data/index.json` warm (it is rebuilt on every
write) and consider more gunicorn threads rather than workers.
