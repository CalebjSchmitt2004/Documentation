"""Login page, sign-out and account management."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from .accounts import (
    access_mode,
    admin_username,
    authenticate,
    current_user,
    password_is_override,
    set_admin_password,
    sign_in,
    sign_out,
    user_store,
    verify_admin_password,
)

bp = Blueprint("auth", __name__)


def settings_store():
    return current_app.extensions["settings"]


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("views.dashboard"))

    error = None
    # With local accounts switched off there is a single identity, so the page
    # only asks for a password. The username is implied.
    accounts_off = not settings_store().accounts_enabled()
    username = admin_username() if accounts_off else ""
    if request.method == "POST":
        password = request.form.get("password") or ""
        submitted = (
            admin_username() if accounts_off else (request.form.get("username") or "").strip()
        )
        username = submitted
        user = authenticate(submitted, password)
        if user is None:
            error = (
                "Incorrect password."
                if accounts_off
                else "That username and password did not match an account."
            )
        else:
            sign_in(user, remember=request.form.get("remember") == "1")
            current_app.logger.info("login: %s (%s)", user.username, user.source)
            target = request.args.get("next") or url_for("views.dashboard")
            # never redirect off-site
            if not target.startswith("/") or target.startswith("//"):
                target = url_for("views.dashboard")
            return redirect(target)

    settings = settings_store()
    return render_template(
        "login.html",
        error=error,
        username=username,
        next=request.args.get("next", ""),
        branding=settings.branding(),
        login_cfg=settings.login(),
        appearance=settings.appearance(),
        palette=settings.active_palette(),
        multi=not accounts_off,
        password_only=accounts_off,
        admin_name=admin_username(),
        brand_suffix=current_app.config.get("APP_BRAND", ""),
        version=current_app.config.get("APP_VERSION", ""),
        logo_href="",
    ), (401 if error else 200)


@bp.post("/logout")
@bp.get("/logout")
def logout():
    sign_out()
    flash("Signed out.", "success")
    return redirect(url_for("auth.login"))


# ---------------------------------------------------------------------------
# accounts (multi-tenant mode only)
# ---------------------------------------------------------------------------
def _require_admin() -> bool:
    user = g.get("user")
    return bool(user and user.is_admin)


@bp.get("/settings/users")
def users():
    if access_mode() != "multi":
        flash("Switch Access mode to “Multi-user” to manage accounts.", "error")
        return redirect(url_for("views.settings"))
    if not _require_admin():
        flash("Only an administrator can manage accounts.", "error")
        return redirect(url_for("views.dashboard"))
    return render_template(
        "users.html",
        page="settings",
        users=user_store().list(),
        orgs=current_app.extensions["store"].list_orgs(),
    )


@bp.post("/settings/users/new")
def user_create():
    if not _require_admin() or access_mode() != "multi":
        flash("Not permitted.", "error")
        return redirect(url_for("views.settings"))
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    if not username or not password:
        flash("Username and password are both required.", "error")
        return redirect(url_for("auth.users"))
    if len(password) < 8:
        flash("Use a password of at least 8 characters.", "error")
        return redirect(url_for("auth.users"))
    try:
        user_store().create(
            username,
            password,
            name=request.form.get("name", ""),
            email=request.form.get("email", ""),
            role=request.form.get("role", "editor"),
            organizations=request.form.getlist("organizations"),
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("auth.users"))
    flash(f"Account “{username}” created.", "success")
    return redirect(url_for("auth.users"))


@bp.post("/settings/users/<username>/update")
def user_update(username: str):
    if not _require_admin() or access_mode() != "multi":
        flash("Not permitted.", "error")
        return redirect(url_for("views.settings"))
    try:
        user_store().update(
            username,
            name=request.form.get("name"),
            email=request.form.get("email"),
            role=request.form.get("role"),
            active=request.form.get("active") == "1",
            organizations=request.form.getlist("organizations"),
            password=request.form.get("password") or None,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("auth.users"))
    flash(f"Account “{username}” updated.", "success")
    return redirect(url_for("auth.users"))


@bp.post("/settings/users/<username>/delete")
def user_delete(username: str):
    if not _require_admin() or access_mode() != "multi":
        flash("Not permitted.", "error")
        return redirect(url_for("views.settings"))
    if username == current_user().username:
        flash("You cannot delete the account you are signed in with.", "error")
        return redirect(url_for("auth.users"))
    if user_store().delete(username):
        flash(f"Account “{username}” deleted.", "success")
    return redirect(url_for("auth.users"))


# ---------------------------------------------------------------------------
# my account: profile and password
# ---------------------------------------------------------------------------
@bp.get("/account")
def account():
    user = g.get("user")
    if not user:
        return redirect(url_for("auth.login"))
    return render_template(
        "account.html",
        page="account",
        user=user,
        accounts_off=not settings_store().accounts_enabled(),
        using_override=password_is_override(),
        env_user=current_app.config["BASIC_AUTH_USERNAME"],
    )


@bp.post("/account/password")
def account_password():
    user = g.get("user")
    if not user:
        return redirect(url_for("auth.login"))

    current = request.form.get("current_password") or ""
    new = request.form.get("new_password") or ""
    confirm = request.form.get("confirm_password") or ""

    if not verify_admin_password(current):
        flash("Your current password is incorrect.", "error")
        return redirect(url_for("auth.account"))
    if new != confirm:
        flash("The new passwords do not match.", "error")
        return redirect(url_for("auth.account"))
    if len(new) < 8:
        flash("Use a new password of at least 8 characters.", "error")
        return redirect(url_for("auth.account"))

    try:
        set_admin_password(new)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("auth.account"))

    # the password just changed, which invalidates the old session fingerprint;
    # issue a fresh cookie so the user is not thrown out of their own session.
    sign_in(user, remember=True)
    flash("Password changed. Use it the next time you sign in.", "success")
    return redirect(url_for("auth.account"))
