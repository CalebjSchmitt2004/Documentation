"""The legacy HTTP Basic Auth challenge page.

Only used when ``DOCS_AUTH_MODE=basic``. The default is the login page.
"""

from __future__ import annotations

from flask import Response, current_app


def challenge() -> Response:
    app_name = current_app.config["APP_NAME"]
    body = (
        "<!doctype html><meta charset='utf-8'>"
        f"<title>Authentication required · {app_name}</title>"
        '<body style="font-family:system-ui,sans-serif;padding:3rem;'
        'background:#0f2438;color:#fff">'
        "<h1 style='font-weight:500'>Authentication required</h1>"
        f"<p>{app_name} is configured for HTTP Basic Auth.</p>"
        "<p style='opacity:.65'>Send credentials with "
        "<code>curl -u user:password</code>.</p></body>"
    )
    resp = Response(body, status=401, mimetype="text/html")
    resp.headers["WWW-Authenticate"] = f'Basic realm="{app_name}", charset="UTF-8"'
    resp.headers["Cache-Control"] = "no-store"
    return resp
