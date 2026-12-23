"""Generate a TOTP QR code PNG for enrolment."""

from __future__ import annotations

import io

import pyotp
import qrcode
from flask import Blueprint, current_app, jsonify, request, send_file

bp = Blueprint("totp", __name__, url_prefix="/totp")


@bp.get("/qr.png")
def qr_png():
    secret = (request.args.get("secret") or "").replace(" ", "").upper()
    label = request.args.get("label") or "Documentation"
    issuer = request.args.get("issuer") or current_app.config["APP_NAME"]
    if not secret:
        return jsonify({"error": "secret is required"}), 400
    try:
        uri = pyotp.TOTP(secret).provisioning_uri(name=label, issuer_name=issuer)
    except Exception:
        return jsonify({"error": "invalid secret"}), 400

    img = qrcode.make(uri, box_size=6, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", max_age=0)


@bp.post("/secret")
def new_secret():
    """Return a fresh base32 secret plus its provisioning URI."""
    secret = pyotp.random_base32()
    label = (request.json or {}).get("label") if request.is_json else request.form.get("label")
    issuer = current_app.config["APP_NAME"]
    uri = pyotp.TOTP(secret).provisioning_uri(name=label or "Documentation", issuer_name=issuer)
    return jsonify({"secret": secret, "uri": uri})
