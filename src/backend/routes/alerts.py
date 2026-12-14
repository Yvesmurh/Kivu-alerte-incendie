"""Centralized role-scoped alert management routes."""
from flask import Blueprint, g, jsonify, request

from extensions import db
from models import Alert, Household
from services.alert_service import (
    VALID_ALERT_STATUSES,
    serialize_alert_for_role,
    update_alert_status_by_authority,
)
from services.auth_service import require_auth, require_roles

alerts_bp = Blueprint("alerts", __name__, url_prefix="/api/alerts")


@alerts_bp.get("")
def list_alerts():
    """Return alerts scoped and privacy-filtered according to caller role."""
    user = getattr(g, "current_user", None)
    role_code = user.role_code if user else "citizen"
    viewer_id = user.id if user else None

    status_filter = request.args.get("status")
    source_filter = request.args.get("source")
    only_active = request.args.get("active") == "1"

    query = Alert.query
    if role_code == "neighborhood_chief":
        if user.quartier_id is None:
            return jsonify([])
        query = query.filter(Alert.quartier_id == user.quartier_id)
    elif role_code == "household_head":
        hh_ids = [h.id for h in Household.query.filter_by(head_user_id=user.id).all()]
        query = query.filter(Alert.household_id.in_(hh_ids)) if hh_ids else query.filter(False)

    if status_filter:
        query = query.filter(Alert.status == status_filter)
    if source_filter:
        query = query.filter(Alert.source == source_filter)
    if only_active:
        query = query.filter(Alert.fin.is_(None))

    alerts = query.order_by(Alert.debut.desc()).limit(100).all()
    return jsonify([serialize_alert_for_role(a, role_code, viewer_id) for a in alerts])


@alerts_bp.get("/<int:alert_id>")
def get_alert(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"erreur": "Alerte introuvable.", "cle": "alerte_introuvable"}), 404

    user = getattr(g, "current_user", None)
    role_code = user.role_code if user else "citizen"
    viewer_id = user.id if user else None

    if role_code == "neighborhood_chief" and user.quartier_id != alert.quartier_id:
        return jsonify({"erreur": "Accès refusé pour ce quartier.", "cle": "acces_refuse"}), 403
    if role_code == "household_head":
        hh = db.session.get(Household, alert.household_id) if alert.household_id else None
        if hh is None or hh.head_user_id != user.id:
            return jsonify({"erreur": "Accès refusé.", "cle": "acces_refuse"}), 403

    return jsonify(serialize_alert_for_role(alert, role_code, viewer_id))


@alerts_bp.patch("/<int:alert_id>/status")
@require_roles("admin", "firefighter")
def change_alert_status(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"erreur": "Alerte introuvable.", "cle": "alerte_introuvable"}), 404

    data = request.get_json(silent=True) or {}
    new_status = str(data.get("status") or "").strip()
    notes = str(data.get("notes") or "").strip()

    if new_status not in VALID_ALERT_STATUSES:
        return jsonify({"erreur": "Statut invalide.", "cle": "statut_invalide"}), 400

    updated = update_alert_status_by_authority(alert, new_status, g.current_user.id, notes)
    return jsonify(serialize_alert_for_role(updated, g.current_user.role_code, g.current_user.id))
