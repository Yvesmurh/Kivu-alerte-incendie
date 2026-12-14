"""Authentication, password hashing, JWT tokens, and RBAC enforcement."""
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from models.auth import User

ROLE_DEFINITIONS = [
    ("admin", "Administrateur"),
    ("firefighter", "Pompier"),
    ("neighborhood_chief", "Chef de quartier"),
    ("household_head", "Chef de ménage"),
    ("citizen", "Citoyen"),
]

VALID_ROLE_CODES = {code for code, _ in ROLE_DEFINITIONS}


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=current_app.config["JWT_EXPIRATION_HOURS"])
    payload = {
        "sub": str(user.id),
        "role": user.role_code,
        "iat": now,
        "exp": exp,
    }
    return jwt.encode(
        payload,
        current_app.config["JWT_SECRET_KEY"],
        algorithm=current_app.config["JWT_ALGORITHM"],
    )


def decode_access_token(token: str) -> dict:
    return jwt.decode(
        token,
        current_app.config["JWT_SECRET_KEY"],
        algorithms=[current_app.config["JWT_ALGORITHM"]],
    )


def load_current_user():
    """Populate flask.g.current_user from Authorization Bearer token if provided."""
    g.current_user = None
    g.auth_error = None

    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header:
        return

    parts = auth_header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        g.auth_error = ("Jeton d'authentification invalide.", "auth_invalide")
        return

    try:
        payload = decode_access_token(parts[1].strip())
        user_id = int(payload["sub"])
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError, KeyError, ValueError):
        g.auth_error = ("Session expirée ou invalide. Reconnectez-vous.", "auth_expiree")
        return

    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        g.auth_error = ("Compte introuvable ou désactivé.", "compte_inactif")
        return

    g.current_user = user


def require_auth(fn):
    """Require a valid authenticated user on the request."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if getattr(g, "auth_error", None):
            msg, cle = g.auth_error
            return jsonify({"erreur": msg, "cle": cle}), 401
        if getattr(g, "current_user", None) is None:
            return jsonify({"erreur": "Authentification requise.", "cle": "auth_requise"}), 401
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles):
    """Require authentication AND that the user holds one of the allowed role codes."""

    def decorator(fn):
        @wraps(fn)
        @require_auth
        def wrapper(*args, **kwargs):
            if g.current_user.role_code not in allowed_roles:
                return jsonify({
                    "erreur": "Accès refusé pour ce rôle.",
                    "cle": "acces_refuse",
                }), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator
