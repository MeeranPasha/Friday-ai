import secrets
import time
from collections import defaultdict

from flask import Blueprint, current_app, jsonify, request, session
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, or_, select

from .extensions import db
from .models import AuditLog, User, utcnow


auth_bp = Blueprint("auth", __name__)
failed_ip_attempts = defaultdict(list)


def json_object():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def ensure_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def require_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        supplied = request.headers.get("X-CSRF-Token")
        if not supplied or not secrets.compare_digest(supplied, ensure_csrf_token()):
            return jsonify({"error": "Invalid or missing CSRF token"}), 403
    return None


def ip_login_limited(ip_address):
    now = time.monotonic()
    attempts = failed_ip_attempts[ip_address]
    attempts[:] = [timestamp for timestamp in attempts if now - timestamp < 900]
    return len(attempts) >= 20


@auth_bp.before_request
def csrf_guard():
    if request.endpoint == "auth.login":
        return None
    return require_csrf()


@auth_bp.post("/login")
def login():
    payload = json_object()
    identifier = payload.get("username", "")
    password = payload.get("password", "")
    remember = payload.get("remember", False) is True

    if not isinstance(identifier, str) or not isinstance(password, str):
        return jsonify({"error": "Username or email and password are required"}), 400

    identifier = identifier.strip()
    if not identifier or not password:
        return jsonify({"error": "Username or email and password are required"}), 400

    ip_address = request.remote_addr or "unknown"
    if ip_login_limited(ip_address):
        return jsonify({"error": "Too many login attempts. Try again later."}), 429

    user = db.session.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == identifier.lower(),
                func.lower(User.email) == identifier.lower(),
            )
        )
    )

    if (
        user is None
        or not user.is_active
        or user.is_locked()
        or not user.check_password(password)
    ):
        if user is not None:
            user.register_failed_login()
            db.session.commit()
        failed_ip_attempts[ip_address].append(time.monotonic())
        return jsonify({"error": "Invalid username or password"}), 401

    user.reset_login_attempts()
    user.last_login_at = utcnow()
    db.session.add(
        AuditLog(
            actor_id=user.id,
            action="LOGIN",
            target_type="USER",
            target_id=str(user.id),
            details="Successful session login",
        )
    )
    db.session.commit()

    session.permanent = True
    login_user(user, remember=remember)
    return jsonify(
        {
            "user": user.to_dict(),
            "csrf_token": ensure_csrf_token(),
        }
    )


@auth_bp.post("/logout")
@login_required
def logout():
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="LOGOUT",
            target_type="USER",
            target_id=str(current_user.id),
            details="Session logout",
        )
    )
    db.session.commit()
    logout_user()
    session.clear()
    return jsonify({"message": "Logged out"})


@auth_bp.get("/me")
@login_required
def me():
    if not current_user.is_active:
        logout_user()
        return jsonify({"error": "Account is inactive"}), 401
    return jsonify({"user": current_user.to_dict(), "csrf_token": ensure_csrf_token()})


@auth_bp.post("/change-password")
@login_required
def change_password():
    payload = json_object()
    current_password = payload.get("current_password", "")
    new_password = payload.get("new_password", "")
    if not isinstance(current_password, str) or not isinstance(new_password, str):
        return jsonify({"error": "Current and new passwords are required"}), 400
    if not current_user.check_password(current_password):
        return jsonify({"error": "Current password is incorrect"}), 400
    if len(new_password) < 8:
        return jsonify({"error": "New password must be at least 8 characters"}), 400
    current_user.set_password(new_password)
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="CHANGE_PASSWORD",
            target_type="USER",
            target_id=str(current_user.id),
            details="User updated account password",
        )
    )
    db.session.commit()
    return jsonify({"message": "Password updated successfully"}), 200
