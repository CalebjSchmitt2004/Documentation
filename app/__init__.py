"""Application factory."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, Response, g, redirect, request, url_for

from .config import Config
from .settings_store import SettingsStore
from .storage import Store


def create_app(config_object: type = Config) -> Flask:
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_object)
    app.config["DATA_DIR"] = Path(app.config["DATA_DIR"])

    store = Store(app.config["DATA_DIR"])
    store.bootstrap()
    app.extensions["store"] = store

    settings = SettingsStore(app.config["DATA_DIR"])
    app.extensions["settings"] = settings
    settings.load()

    if not (store.root / "index.json").exists():
        store.build_index()

    from .api import bp as api_bp
    from .auth_views import bp as auth_views_bp
    from .filters import register_filters
    from .onboarding import bp as onboarding_bp
    from .ipam_views import bp as ipam_bp
    from .network_views import bp as netops_bp
    from .rack_views import bp as racks_bp
    from .totp import bp as totp_bp
    from .views import bp as views_bp

    app.register_blueprint(auth_views_bp)
    app.register_blueprint(views_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(totp_bp)
    app.register_blueprint(onboarding_bp)
    app.register_blueprint(ipam_bp)
    app.register_blueprint(netops_bp)
    app.register_blueprint(racks_bp)

    register_filters(app)

    # ------------------------------------------------------------------
    # effective branding: settings.json wins, env is the fallback
    # ------------------------------------------------------------------
    @app.before_request
    def _apply_branding():
        branding = settings.branding()
        app.config["APP_NAME"] = branding.get("app_name") or app.config["APP_NAME"]

    # ------------------------------------------------------------------
    # auth
    # ------------------------------------------------------------------
    @app.before_request
    def _guard():
        from .auth import check_auth

        result = check_auth()
        if result is not None:
            return result
        return None

    # ------------------------------------------------------------------
    # generated palette CSS + uploaded logo
    # ------------------------------------------------------------------
    @app.get("/static/instance/palette.css")
    def instance_palette_css():
        from .settings_store import palette_css

        css = palette_css(settings.active_palette())
        return Response(css, mimetype="text/css", headers={"Cache-Control": "no-store"})

    @app.get("/instance/logo")
    def instance_logo():
        path = settings.logo_path()
        if not path:
            return Response(status=404)
        from flask import send_file

        return send_file(path, max_age=0)

    # ------------------------------------------------------------------
    # first run: send an empty vault to the welcome page
    # ------------------------------------------------------------------
    @app.before_request
    def _first_run():
        if request.method not in ("GET", "HEAD"):
            return None
        path = request.path
        if path.startswith(
            (
                "/static/",
                "/healthz",
                "/welcome",
                "/api/",
                "/totp/",
                "/login",
                "/logout",
                "/instance/",
                "/settings",
            )
        ):
            return None
        if not getattr(g, "user", None):
            return None
        try:
            if store.list_orgs():
                return None
        except OSError:
            # a vault we cannot read is not "empty" — let the request continue
            # and surface the real error rather than bouncing to onboarding
            return None
        return redirect(url_for("onboarding.welcome"))

    @app.errorhandler(404)
    def _404(err):
        from flask import render_template

        if not getattr(g, "user", None):
            return redirect(url_for("auth.login"))
        return render_template(
            "error.html",
            code=404,
            title="Page not found",
            message="That record or page doesn't exist. It may have been moved to the trash.",
        ), 404

    @app.errorhandler(500)
    def _500(err):
        from flask import render_template

        try:
            return render_template(
                "error.html",
                code=500,
                title="Server error",
                message="Something went wrong while handling this request.",
            ), 500
        except Exception:
            return "Server error", 500

    # ------------------------------------------------------------------
    # tolerate trailing slashes: /o/acme/ and /o/acme/?tab=x are what people
    # paste and what browsers add, and a 404 there is pure friction.
    # ------------------------------------------------------------------
    @app.before_request
    def _strip_trailing_slash():
        """Accept /o/acme/ as /o/acme.

        Only when the stripped path is a route this app actually serves —
        otherwise ``/api/v1/`` (a real route whose canonical form ends in a
        slash) would redirect to ``/api/v1``, which redirects back, forever.
        """
        path = request.path
        if len(path) <= 1 or not path.endswith("/"):
            return None
        stripped = path.rstrip("/") or "/"
        adapter = app.url_map.bind_to_environ(request.environ)
        try:
            adapter.match(stripped, method=request.method)
        except Exception:
            # no route for the stripped form: leave the request alone so the
            # normal 404 or the real route (e.g. /api/v1/) handles it
            return None
        target = stripped
        if request.query_string:
            target += "?" + request.query_string.decode("latin-1")
        return redirect(target, code=308)

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    return app
