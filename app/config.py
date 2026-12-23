"""Configuration for Documentation.

Everything is driven by environment variables so the same image works in a
homelab, a container or behind a reverse proxy.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y"}


class Config:
    # --- identity ---------------------------------------------------------
    # These are only the *defaults*. The Settings panel writes to
    # data/settings.json, and that always wins over what is set here.
    APP_NAME = os.environ.get("APP_NAME", "Documentation")
    APP_BRAND = os.environ.get("APP_BRAND", "Self-hosted documentation vault")
    APP_VERSION = "1.0.0"

    # --- auth -------------------------------------------------------------
    # "login"  → a themed sign-in page at /login (default)
    # "basic"  → native HTTP Basic Auth dialog (legacy / no-JS clients)
    AUTH_MODE = os.environ.get("DOCS_AUTH_MODE", "login").strip().lower()
    # How long a "remember me" sign-in lasts. Flask uses a timedelta string.
    PERMANENT_SESSION_LIFETIME = int(os.environ.get("DOCS_SESSION_DAYS", "30")) * 86400
    # Bootstrap admin. In "multi" access mode this stays usable as a
    # break-glass account so you can never lock yourself out.
    BASIC_AUTH_USERNAME = os.environ.get("DOCS_USER", "admin")
    BASIC_AUTH_PASSWORD = os.environ.get("DOCS_PASSWORD", "changeme")
    # When true the browser is also given a signed session cookie so the
    # login dialog is not re-shown on every navigation (Basic Auth is still
    # validated on every single request).
    SESSION_ENABLED = _bool("DOCS_SESSION", True)
    # Set DOCS_TRUST_PROXY_AUTH=1 when a reverse proxy already authenticates
    # users (Authelia / oauth2-proxy / Tailscale). The header below is trusted
    # verbatim, so only enable this behind such a proxy.
    TRUST_PROXY_AUTH = _bool("DOCS_TRUST_PROXY_AUTH", False)
    TRUST_PROXY_AUTH_HEADER = os.environ.get("DOCS_TRUST_PROXY_AUTH_HEADER", "X-Forwarded-User")
    SECRET_KEY = os.environ.get("DOCS_SECRET_KEY", "dev-only-change-me")

    # Set only by start_test_server.py. Advertised on /healthz so write-capable
    # test tooling can refuse to touch a real vault.
    EPHEMERAL_VAULT = _bool("DOCS_EPHEMERAL_VAULT", False)

    # --- storage ----------------------------------------------------------
    DATA_DIR = Path(os.environ.get("DOCS_DATA_DIR", BASE_DIR / "data")).resolve()

    # --- uploads ----------------------------------------------------------
    MAX_CONTENT_LENGTH = int(os.environ.get("DOCS_MAX_UPLOAD_MB", "512")) * 1024 * 1024
    ALLOWED_UPLOAD_EXTENSIONS = None  # None = allow every extension / exact file type

    # --- preferences ------------------------------------------------------
    PAGE_SIZE = int(os.environ.get("DOCS_PAGE_SIZE", "25"))
    DEFAULT_THEME = os.environ.get("DOCS_THEME", "light")  # light | dark

    # --- misc -------------------------------------------------------------
    JSON_SORT_KEYS = False
    TEMPLATES_AUTO_RELOAD = True
    SEND_FILE_MAX_AGE_DEFAULT = 0
