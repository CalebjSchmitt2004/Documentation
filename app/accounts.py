"""Accounts and authentication.

Two modes, chosen in Settings → Access:

``single``
    One admin account. Credentials come from the environment
    (``DOCS_USER`` / ``DOCS_PASSWORD``), exactly as before. No user table.

``multi``
    Several accounts live in ``data/users.json`` with a scrypt password hash,
    an optional role and an optional list of organizations they may see. The
    environment credentials keep working as a break-glass admin so you can
    never lock yourself out.

Sessions
--------
The browser gets a signed session cookie after signing in at ``/login``.
Users who would rather have the native browser dialog can still send HTTP
Basic Auth — it is accepted everywhere, which keeps scripts and ``curl``
working unchanged.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import current_app, g, session

from .storage import read_json, write_json
from .utils import iso

USERS_FILE = "users.json"
SESSION_USER = "itg_user"
SESSION_STAMP = "itg_auth"
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1


# ---------------------------------------------------------------------------
# password hashing
# ---------------------------------------------------------------------------
def hash_password(password: str, *, salt: str | None = None) -> str:
    """Return ``scrypt$<n>$<r>$<p>$<salt>$<hash>``."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=32,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt, expected = str(encoded).split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=32,
        )
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------------
# users
# ---------------------------------------------------------------------------
@dataclass
class User:
    username: str
    name: str = ""
    email: str = ""
    role: str = "admin"  # admin | editor | viewer
    organizations: list[str] = field(default_factory=list)  # [] = all
    password_hash: str = ""
    active: bool = True
    created_at: str = ""
    updated_at: str = ""
    source: str = "local"  # local | env

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_viewer(self) -> bool:
        return self.role == "viewer"

    def to_dict(self, include_hash: bool = False) -> dict[str, Any]:
        out = {
            "username": self.username,
            "name": self.name or self.username,
            "email": self.email,
            "role": self.role,
            "organizations": list(self.organizations),
            "active": self.active,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "source": self.source,
        }
        if include_hash:
            out["password_hash"] = self.password_hash
        return out

    def can_see(self, org_id: str) -> bool:
        if self.is_admin or not self.organizations:
            return True
        return org_id in self.organizations


class UserStore:
    """data/users.json — small enough to read whole, big enough to matter."""

    def __init__(self, data_dir: Path):
        self.root = Path(data_dir)

    @property
    def path(self) -> Path:
        return self.root / USERS_FILE

    def _read(self) -> list[dict[str, Any]]:
        data = read_json(self.path, {"users": []}) or {}
        users = data.get("users") if isinstance(data, dict) else data
        return [u for u in (users or []) if isinstance(u, dict) and u.get("username")]

    def _write(self, users: list[dict[str, Any]]) -> None:
        write_json(self.path, {"users": users, "updated_at": iso()})

    def list(self) -> list[User]:
        return [
            User(**{k: v for k, v in u.items() if k in User.__dataclass_fields__})
            for u in self._read()
        ]

    def get(self, username: str) -> User | None:
        wanted = str(username or "").lower()
        for user in self.list():
            if user.username.lower() == wanted:
                return user
        return None

    def count(self) -> int:
        return len(self._read())

    def create(self, username: str, password: str, **fields: Any) -> User:
        username = (username or "").strip()
        if not username:
            raise ValueError("username is required")
        if self.get(username):
            raise ValueError(f"user “{username}” already exists")
        now = iso()
        record = {
            "username": username,
            "name": fields.get("name") or username,
            "email": fields.get("email", ""),
            "role": fields.get("role", "admin"),
            "organizations": list(fields.get("organizations") or []),
            "password_hash": hash_password(password),
            "active": bool(fields.get("active", True)),
            "created_at": now,
            "updated_at": now,
            "source": "local",
        }
        users = self._read()
        users.append(record)
        self._write(users)
        return User(**{k: v for k, v in record.items() if k in User.__dataclass_fields__})

    def update(self, username: str, **fields: Any) -> User:
        users = self._read()
        wanted = str(username or "").lower()
        for record in users:
            if record["username"].lower() != wanted:
                continue
            for key in ("name", "email", "role", "active"):
                if key in fields and fields[key] is not None:
                    record[key] = fields[key]
            if "organizations" in fields and fields["organizations"] is not None:
                record["organizations"] = list(fields["organizations"])
            if fields.get("password"):
                record["password_hash"] = hash_password(fields["password"])
            record["updated_at"] = iso()
            self._write(users)
            return User(**{k: v for k, v in record.items() if k in User.__dataclass_fields__})
        raise ValueError(f"no user “{username}”")

    def delete(self, username: str) -> bool:
        users = self._read()
        wanted = str(username or "").lower()
        kept = [u for u in users if u["username"].lower() != wanted]
        if len(kept) == len(users):
            return False
        self._write(kept)
        return True


# ---------------------------------------------------------------------------
# auth helpers
# ---------------------------------------------------------------------------
def settings_store():
    return current_app.extensions["settings"]


def user_store() -> UserStore:
    return UserStore(current_app.config["DATA_DIR"])


def env_admin() -> User:
    """The environment-configured account, always able to sign in."""
    return User(
        username=(
            settings_store().auth().get("admin_username")
            or current_app.config["BASIC_AUTH_USERNAME"]
        ),
        name="Administrator",
        role="admin",
        source="env",
    )


def _fingerprint() -> str:
    """Session fingerprint for the env admin; changes when the password does."""
    salt = current_app.config["SECRET_KEY"].encode()
    user = admin_username()
    # include the override hash (if any) so changing the password in the UI
    # invalidates every existing session, exactly like an env password change.
    override = ""
    with contextlib.suppress(Exception):
        override = settings_store().auth().get("admin_password_hash") or ""
    password = override or current_app.config["BASIC_AUTH_PASSWORD"]
    return hashlib.sha256(salt + user.encode() + password.encode()).hexdigest()


def _parse_basic(header: str) -> tuple[str, str] | None:
    try:
        scheme, payload = header.split(" ", 1)
    except ValueError:
        return None
    if scheme.lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(payload, validate=True).decode("utf-8", "replace")
    except Exception:
        return None
    if ":" not in decoded:
        return None
    return tuple(decoded.split(":", 1))  # type: ignore[return-value]


def authenticate(username: str, password: str) -> User | None:
    """Validate a username/password pair against env creds then users.json."""
    username = (username or "").strip()
    if not username or not password:
        return None

    store = settings_store()
    auth_cfg = store.auth()
    exp_user = auth_cfg.get("admin_username") or current_app.config["BASIC_AUTH_USERNAME"]

    if hmac.compare_digest(username, exp_user):
        override = auth_cfg.get("admin_password_hash") or ""
        if override:
            if verify_password(password, override):
                return env_admin()
        elif hmac.compare_digest(password, current_app.config["BASIC_AUTH_PASSWORD"]):
            return env_admin()

    if settings_store().is_multi_tenant():
        user = user_store().get(username)
        if user and user.active and verify_password(password, user.password_hash):
            return user
    return None


def admin_username() -> str:
    """The name shown on the password-only login page."""
    return (
        settings_store().auth().get("admin_username") or current_app.config["BASIC_AUTH_USERNAME"]
    )


def verify_admin_password(password: str) -> bool:
    """Check a password against the UI override, falling back to the env var."""
    override = settings_store().auth().get("admin_password_hash") or ""
    if override:
        return verify_password(password, override)
    return hmac.compare_digest(password, current_app.config["BASIC_AUTH_PASSWORD"])


def set_admin_password(password: str) -> None:
    """Persist a new admin password hash (env password stops being used)."""
    if len(password or "") < 8:
        raise ValueError("Use a password of at least 8 characters.")
    settings_store().save({"auth": {"admin_password_hash": hash_password(password)}})


def password_is_override() -> bool:
    return bool(settings_store().auth().get("admin_password_hash"))


def basic_auth_user(header: str) -> User | None:
    parsed = _parse_basic(header)
    if not parsed:
        return None
    return authenticate(*parsed)


def session_user() -> User | None:
    """Resolve the signed session cookie, if any."""
    stamp = session.get(SESSION_STAMP)
    username = session.get(SESSION_USER)
    if not stamp or not username:
        return None

    # The env account is invalidated whenever its password changes.
    if hmac.compare_digest(str(stamp), _fingerprint()):
        if str(username) == admin_username():
            return env_admin()
    elif settings_store().is_multi_tenant():
        user = user_store().get(str(username))
        if user and user.active and stamp == _user_stamp(user):
            return user
    return None


def _user_stamp(user: User) -> str:
    raw = f"{user.username}:{user.password_hash}:{current_app.config['SECRET_KEY']}"
    return hashlib.sha256(raw.encode()).hexdigest()


def sign_in(user: User, remember: bool = True) -> None:
    """Issue the session cookie for a verified user."""
    session.clear() if not remember else None
    session[SESSION_USER] = user.username
    session.permanent = bool(remember)
    session[SESSION_STAMP] = _fingerprint() if user.source == "env" else _user_stamp(user)


def sign_out() -> None:
    for key in (SESSION_USER, SESSION_STAMP):
        session.pop(key, None)


def current_user() -> User:
    return getattr(g, "user", None) or env_admin()


def is_authenticated() -> bool:
    return bool(getattr(g, "user", None))


def access_mode() -> str:
    """Account mode: "multi" when local accounts are enabled, else "single"."""
    return "multi" if settings_store().accounts_enabled() else "single"


def visible_orgs(orgs: list[dict]) -> list[dict]:
    """Filter organizations down to what the signed-in user may see."""
    user = getattr(g, "user", None)
    if not user or user.is_admin or not user.organizations:
        return orgs
    allowed = set(user.organizations)
    return [o for o in orgs if o.get("id") in allowed]
