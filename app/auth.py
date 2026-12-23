"""Request authentication guard.

The browser-facing sign-in is now its own page (``/login``). This module only
decides, for each request, whether it is allowed through:

1. ``/healthz``, ``/login``, ``/static`` and the logo asset are always open.
2. An ``Authorization: Basic`` header is accepted anywhere (scripts, ``curl``,
   monitoring) using the same credential check as the login form.
3. Otherwise the signed session cookie is used.
4. If neither works: browsers are redirected to ``/login``; requests that look
   like an API call get a JSON ``401``.

``DOCS_AUTH_MODE=basic`` keeps the old behaviour — a native
``WWW-Authenticate`` challenge instead of the login page — for anyone whose
tooling depends on it.
"""

from __future__ import annotations

from flask import current_app, g, redirect, request, url_for

from .accounts import basic_auth_user, session_user

PUBLIC_PREFIXES = ("/static/", "/login", "/logout", "/healthz")
PUBLIC_EXACT = {"/favicon.ico", "/instance/logo"}


def _wants_json() -> bool:
    if request.path.startswith("/api/"):
        return True
    accept = (request.headers.get("Accept") or "").lower()
    return "application/json" in accept and "text/html" not in accept


def _safe_next() -> str:
    target = request.full_path if request.query_string else request.path
    if not target.startswith("/") or target.startswith("//"):
        return ""
    return target


def check_auth():
    """Populate ``g.user`` or return a challenge/redirect."""
    path = request.path
    if path.startswith(PUBLIC_PREFIXES) or path in PUBLIC_EXACT:
        return None

    # 1. HTTP Basic Auth — accepted everywhere, keeps scripts working.
    header = request.headers.get("Authorization", "")
    if header:
        user = basic_auth_user(header)
        if user:
            g.user = user
            g.username = user.username
            g.auth_source = "basic"
            return None
        # A client that *sent* credentials and got them wrong must get a 401,
        # never a redirect: curl -u wrong:wrong would otherwise follow the
        # redirect to /login and report success.
        if _wants_json():
            return {
                "errors": [{"status": "401", "title": "unauthorized", "detail": "Bad credentials"}]
            }, 401
        from .legacy_basic import challenge

        return challenge()

    # 2. Trusted proxy (Authelia / oauth2-proxy / Tailscale).
    if current_app.config.get("TRUST_PROXY_AUTH"):
        from .accounts import env_admin

        header_name = current_app.config.get("TRUST_PROXY_AUTH_HEADER", "X-Forwarded-User")
        username = request.headers.get(header_name)
        if username:
            user = env_admin()
            user.username = username
            user.name = username
            g.user, g.username, g.auth_source = user, username, "proxy"
            return None

    # 3. Signed session cookie.
    user = session_user()
    if user:
        g.user = user
        g.username = user.username
        g.auth_source = "session"
        return None

    # 4. Nothing worked.
    if current_app.config.get("AUTH_MODE") == "basic":
        from .legacy_basic import challenge  # native dialog, opt-in only

        return challenge()

    if _wants_json():
        return {
            "errors": [{"status": "401", "title": "unauthorized", "detail": "Sign in at /login"}]
        }, 401

    return redirect(url_for("auth.login", next=_safe_next()))
