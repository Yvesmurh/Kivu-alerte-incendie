"""Admin management routes (RBAC-protected) and public geography/emergency info."""
import logging

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Commune, EmergencyService, FirefighterProfile, Quartier, Role, User
from services.auth_service import VALID_ROLE_CODES, hash_password, require_roles

logger = logging.getLogger(__name__)
admin_bp = Blueprint("admin", __name__, url_prefix="/api")


@admin_bp.get("/communes")
def list_communes():
    """Public list of Bukavu communes with their neighborhoods."""
    communes = Commune.query.order_by(Commune.nom).all()
    result = []
    for c in communes:
        quartiers = (
            Quartier.query.filter_by(commune_id=c.id)
            .order_by(Quartier.nom)
            .all()
        )
        result.append({
            "id": c.id,
            "nom": c.nom,
            "code": c.code,
            "quartiers": [q.to_dict() for q in quartiers],
        })
    return jsonify(result)


@admin_bp.get("/emergency-services")
def list_emergency_services():
    """Public directory of active emergency services configured by administrators."""
    services = (
        EmergencyService.query.filter_by(is_active=True)
        .order_by(EmergencyService.display_order, EmergencyService.id)
        .all()
    )
    return jsonify([s.to_dict() for s in services])


@admin_bp.get("/admin/users")
@require_roles("admin")
def admin_list_users():
    """List all users (admin only)."""
    role_filter = request.args.get("role")
    query = User.query
    if role_filter:
        query = query.join(Role).filter(Role.code == role_filter)
    users = query.order_by(User.id.desc()).all()
    return jsonify([u.to_dict() for u in users])


@admin_bp.post("/admin/users")
@require_roles("admin")
def admin_create_user():
    """Create a user with any role (admin only)."""
    data = request.get_json(silent=True) or {}

    role_code = str(data.get("role") or "").strip().lower()
    if role_code not in VALID_ROLE_CODES:
        return jsonify({"erreur": "Rôle invalide.", "cle": "role_invalide"}), 400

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

    if role_code == "neighborhood_chief" and quartier is None:
        return jsonify({
            "erreur": "Un chef de quartier doit être affecté à un quartier.",
            "cle": "quartier_requis",
        }), 400

    role = Role.query.filter_by(code=role_code).one()
    user = User(
        role_id=role.id,
        full_name=full_name[:120],
        email=email,
        phone=phone,
        password_hash=hash_password(password),
        quartier_id=quartier.id if quartier else None,
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(user)
    try:
        db.session.flush()
        if role_code == "firefighter":
            badge = str(data.get("badge_number") or f"FF-{user.id:04d}").strip()
            station = str(data.get("station_name") or "Caserne Bukavu").strip()
            db.session.add(
                FirefighterProfile(
                    user_id=user.id,
                    badge_number=badge[:40],
                    station_name=station[:120],
                    commune_id=quartier.commune_id if quartier else None,
                )
            )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({
            "erreur": "Conflit d'identifiant (email, téléphone ou matricule déjà utilisé).",
            "cle": "compte_existant",
        }), 409

    logger.info("Admin created user_id=%s role=%s", user.id, role_code)
    return jsonify(user.to_dict()), 201


@admin_bp.patch("/admin/users/<int:user_id>")
@require_roles("admin")
def admin_update_user(user_id):
    """Update a user's role, active flag, full name, or neighborhood assignment."""
    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({"erreur": "Utilisateur introuvable.", "cle": "utilisateur_introuvable"}), 404

    data = request.get_json(silent=True) or {}

    if "full_name" in data:
        name = str(data.get("full_name") or "").strip()
        if len(name) < 2:
            return jsonify({"erreur": "Nom complet requis.", "cle": "nom_invalide"}), 400
        user.full_name = name[:120]

    if "is_active" in data:
        user.is_active = bool(data["is_active"])

    if "quartier_id" in data:
        qid = data["quartier_id"]
        if qid is None:
            user.quartier_id = None
        else:
            quartier = db.session.get(Quartier, qid) if isinstance(qid, int) else None
            if quartier is None:
                return jsonify({"erreur": "Quartier introuvable.", "cle": "quartier_introuvable"}), 404
            user.quartier_id = quartier.id

    if "role" in data:
        role_code = str(data["role"] or "").strip().lower()
        if role_code not in VALID_ROLE_CODES:
            return jsonify({"erreur": "Rôle invalide.", "cle": "role_invalide"}), 400
        role = Role.query.filter_by(code=role_code).one()
        user.role_id = role.id

    if user.role_code == "neighborhood_chief" and user.quartier_id is None:
        db.session.rollback()
        return jsonify({
            "erreur": "Un chef de quartier doit être affecté à un quartier.",
            "cle": "quartier_requis",
        }), 400

    db.session.commit()
    return jsonify(user.to_dict())


@admin_bp.post("/admin/communes")
@require_roles("admin")
def admin_create_commune():
    data = request.get_json(silent=True) or {}
    nom = str(data.get("nom") or "").strip()
    code = str(data.get("code") or nom[:12]).strip().upper()
    if not nom:
        return jsonify({"erreur": "Nom de commune requis.", "cle": "nom_invalide"}), 400
    commune = Commune(nom=nom[:80], code=code[:32])
    db.session.add(commune)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"erreur": "Commune déjà existante.", "cle": "conflit_commune"}), 409
    return jsonify(commune.to_dict()), 201


@admin_bp.post("/admin/quartiers")
@require_roles("admin")
def admin_create_quartier():
    data = request.get_json(silent=True) or {}
    commune_id = data.get("commune_id")
    nom = str(data.get("nom") or "").strip()
    commune = db.session.get(Commune, commune_id) if isinstance(commune_id, int) else None
    if commune is None:
        return jsonify({"erreur": "Commune introuvable.", "cle": "commune_introuvable"}), 404
    if not nom:
        return jsonify({"erreur": "Nom de quartier requis.", "cle": "nom_invalide"}), 400
    try:
        lat = float(data["latitude"])
        lon = float(data["longitude"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"erreur": "Coordonnées latitude/longitude valides requises.", "cle": "coords_invalides"}), 400

    quartier = Quartier(commune_id=commune.id, nom=nom[:80], latitude=lat, longitude=lon)
    db.session.add(quartier)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"erreur": "Ce quartier existe déjà dans cette commune.", "cle": "conflit_quartier"}), 409
    return jsonify(quartier.to_dict()), 201


@admin_bp.get("/admin/emergency-services")
@require_roles("admin")
def admin_list_emergency_services():
    services = EmergencyService.query.order_by(EmergencyService.display_order, EmergencyService.id).all()
    return jsonify([s.to_dict() for s in services])


@admin_bp.post("/admin/emergency-services")
@require_roles("admin")
def admin_create_emergency_service():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    service_type = str(data.get("service_type") or "fire").strip()
    phone = str(data.get("phone") or "").strip()
    if not name or not phone:
        return jsonify({"erreur": "Nom et téléphone requis.", "cle": "champs_requis"}), 400

    service = EmergencyService(
        name=name[:120],
        service_type=service_type[:40],
        phone=phone[:64],
        commune_id=data.get("commune_id"),
        is_active=bool(data.get("is_active", True)),
        display_order=int(data.get("display_order", 0)),
    )
    db.session.add(service)
    db.session.commit()
    return jsonify(service.to_dict()), 201


@admin_bp.patch("/admin/emergency-services/<int:service_id>")
@require_roles("admin")
def admin_update_emergency_service(service_id):
    service = db.session.get(EmergencyService, service_id)
    if service is None:
        return jsonify({"erreur": "Service introuvable.", "cle": "non_trouve"}), 404
    data = request.get_json(silent=True) or {}
    if "name" in data and str(data["name"]).strip():
        service.name = str(data["name"]).strip()[:120]
    if "service_type" in data:
        service.service_type = str(data["service_type"]).strip()[:40]
    if "phone" in data and str(data["phone"]).strip():
        service.phone = str(data["phone"]).strip()[:64]
    if "is_active" in data:
        service.is_active = bool(data["is_active"])
    if "display_order" in data:
        service.display_order = int(data["display_order"])
    db.session.commit()
    return jsonify(service.to_dict())

