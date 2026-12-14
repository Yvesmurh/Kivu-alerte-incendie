"""Authentication and user session routes."""
import logging

from flask import Blueprint, g, jsonify, request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Quartier, Role, User
from services.auth_service import (
    create_access_token,
    hash_password,
    require_auth,
    verify_password,
)

logger = logging.getLogger(__name__)
auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/register")
def register():
    """Register a citizen account. Privileged roles must be created by an admin."""
    data = request.get_json(silent=True) or {}

    requested_role = str(data.get("role") or "citizen").strip().lower()
    if requested_role != "citizen":
        return jsonify({
            "erreur": "Seuls les comptes citoyens peuvent être créés par auto-inscription.",
            "cle": "role_non_autorise",
        }), 403

    full_name = str(data.get("full_name") or "").strip()
    email = str(data.get("email") or "").strip().lower() or None
    phone = str(data.get("phone") or "").strip() or None
    password = str(data.get("password") or "")
    quartier_id = data.get("quartier_id")

    if len(full_name) < 2:
        return jsonify({"erreur": "Nom complet requis.", "cle": "nom_invalide"}), 400
    if not email and not phone:
        return jsonify({
            "erreur": "Un email ou un numéro de téléphone est requis.",
            "cle": "identifiant_requis",
        }), 400
    if len(password) < 6:
        return jsonify({
            "erreur": "Le mot de passe doit contenir au moins 6 caractères.",
            "cle": "mot_de_passe_court",
        }), 400

    quartier = None
    if quartier_id is not None:
        quartier = db.session.get(Quartier, quartier_id) if isinstance(quartier_id, int) else None
        if quartier is None:
            return jsonify({"erreur": "Quartier introuvable.", "cle": "quartier_introuvable"}), 404

    citizen_role = Role.query.filter_by(code="citizen").first()
    if citizen_role is None:
        return jsonify({"erreur": "Configuration des rôles manquante.", "cle": "erreur_interne"}), 500

    user = User(
        role_id=citizen_role.id,
        full_name=full_name[:120],
        email=email,
        phone=phone,
        password_hash=hash_password(password),
        quartier_id=quartier.id if quartier else None,
        is_active=True,
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({
            "erreur": "Un compte existe déjà avec cet email ou ce téléphone.",
            "cle": "compte_existant",
        }), 409

    token = create_access_token(user)
    logger.info("New citizen user registered: user_id=%s", user.id)
    return jsonify({"access_token": token, "user": user.to_dict()}), 201


@auth_bp.post("/login")
def login():
    """Authenticate any user role by email or phone and return a JWT token."""
    data = request.get_json(silent=True) or {}
    identifier = str(
        data.get("identifier") or data.get("email") or data.get("phone") or ""
    ).strip()
    password = str(data.get("password") or "")

    if not identifier or not password:
        return jsonify({
            "erreur": "Identifiant et mot de passe requis.",
            "cle": "identifiants_requis",
        }), 400

    user = User.query.filter(
        or_(User.email == identifier.lower(), User.phone == identifier)
    ).first()

    if user is None or not verify_password(user.password_hash, password):
        return jsonify({
            "erreur": "Identifiant ou mot de passe incorrect.",
            "cle": "identifiants_invalides",
        }), 401

    if not user.is_active:
        return jsonify({
            "erreur": "Ce compte est désactivé.",
            "cle": "compte_inactif",
        }), 403

    token = create_access_token(user)
    logger.info("User logged in: user_id=%s role=%s", user.id, user.role_code)
    return jsonify({"access_token": token, "user": user.to_dict()})


@auth_bp.get("/me")
@require_auth
def me():
    """Return the authenticated user's profile."""
    return jsonify({"user": g.current_user.to_dict()})


@auth_bp.get("/roles")
def list_roles():
    """Return available system roles."""
    roles = Role.query.order_by(Role.id).all()
    return jsonify([r.to_dict() for r in roles])
