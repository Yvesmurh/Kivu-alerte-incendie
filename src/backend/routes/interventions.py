"""Firefighter intervention and neighborhood chief coordination routes."""
from flask import Blueprint, g, jsonify, request

from extensions import db
from models import Alert, Intervention
from services.alert_service import serialize_alert_for_role
from services.auth_service import require_roles
from services.intervention_service import (
    FIRE_CAUSE_CATEGORIES,
    accept_intervention,
    acknowledge_alert_as_chief,
    mark_community_assistance,
    reject_intervention,
    serialize_intervention,
    update_intervention_status,
)

interventions_bp = Blueprint("interventions", __name__, url_prefix="/api")


@interventions_bp.get("/interventions")
@require_roles("firefighter", "admin")
def list_interventions():
    scope = request.args.get("scope", "all")  # active, history, all
    query = Intervention.query
    if scope == "active":
        query = query.filter(Intervention.status != "resolved")
    elif scope == "history":
        query = query.filter(Intervention.status == "resolved")

    interventions = query.order_by(Intervention.assigned_at.desc(), Intervention.id.desc()).all()
    return jsonify([serialize_intervention(iv) for iv in interventions])


@interventions_bp.get("/interventions/causes")
@require_roles("firefighter", "admin")
def list_fire_causes():
    return jsonify(FIRE_CAUSE_CATEGORIES)


@interventions_bp.post("/interventions/<int:intervention_id>/accept")
@require_roles("firefighter", "admin")
def accept_assignment(intervention_id):
    iv = db.session.get(Intervention, intervention_id)
    if iv is None:
        return jsonify({"erreur": "Intervention introuvable.", "cle": "intervention_introuvable"}), 404
    try:
        updated = accept_intervention(iv, g.current_user)
    except ValueError as err:
        return jsonify({"erreur": str(err), "cle": "transition_invalide"}), 400
    return jsonify(serialize_intervention(updated))


@interventions_bp.post("/interventions/<int:intervention_id>/reject")
@require_roles("firefighter", "admin")
def reject_assignment(intervention_id):
    iv = db.session.get(Intervention, intervention_id)
    if iv is None:
        return jsonify({"erreur": "Intervention introuvable.", "cle": "intervention_introuvable"}), 404
    data = request.get_json(silent=True) or {}
    reason = str(data.get("reason") or "").strip()
    try:
        updated = reject_intervention(iv, g.current_user, reason=reason)
    except ValueError as err:
        return jsonify({"erreur": str(err), "cle": "transition_invalide"}), 400
    return jsonify(serialize_intervention(updated))


@interventions_bp.patch("/interventions/<int:intervention_id>/status")
@require_roles("firefighter", "admin")
def change_intervention_status(intervention_id):
    iv = db.session.get(Intervention, intervention_id)
    if iv is None:
        return jsonify({"erreur": "Intervention introuvable.", "cle": "intervention_introuvable"}), 404

    data = request.get_json(silent=True) or {}
    new_status = str(data.get("status") or "").strip()
    if not new_status:
        return jsonify({"erreur": "Statut requis.", "cle": "statut_requis"}), 400

    try:
        updated = update_intervention_status(
            iv,
            new_status,
            g.current_user,
            report=data.get("report"),
            cause_category=data.get("cause_category"),
            damage_summary=data.get("damage_summary"),
            casualties_reported=data.get("casualties_reported"),
        )
    except ValueError as err:
        return jsonify({"erreur": str(err), "cle": "transition_invalide"}), 400

    return jsonify(serialize_intervention(updated))


# ---------- Neighborhood Chief (Chef de quartier) simple interface APIs ----------

@interventions_bp.get("/chief/alerts")
@require_roles("neighborhood_chief")
def chief_neighborhood_alerts():
    """Return ONLY alerts belonging to the authenticated chief's assigned neighborhood."""
    user = g.current_user
    if user.quartier_id is None:
        return jsonify([])

    only_active = request.args.get("active", "1") == "1"
    query = Alert.query.filter(Alert.quartier_id == user.quartier_id)
    if only_active:
        query = query.filter(Alert.fin.is_(None))
    alerts = query.order_by(Alert.debut.desc()).limit(30).all()

    return jsonify([
        serialize_alert_for_role(a, "neighborhood_chief", user.id) for a in alerts
    ])


@interventions_bp.post("/chief/alerts/<int:alert_id>/acknowledge")
@require_roles("neighborhood_chief")
def chief_acknowledge(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"erreur": "Alerte introuvable.", "cle": "alerte_introuvable"}), 404

    data = request.get_json(silent=True) or {}
    notes = str(data.get("notes") or "").strip()
    try:
        acknowledge_alert_as_chief(alert, g.current_user, notes=notes)
    except PermissionError as err:
        return jsonify({"erreur": str(err), "cle": "acces_refuse"}), 403

    return jsonify(serialize_alert_for_role(alert, "neighborhood_chief", g.current_user.id))


@interventions_bp.post("/chief/alerts/<int:alert_id>/community-assistance")
@require_roles("neighborhood_chief")
def chief_community_assistance(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"erreur": "Alerte introuvable.", "cle": "alerte_introuvable"}), 404

    data = request.get_json(silent=True) or {}
    notes = str(data.get("notes") or "").strip()
    try:
        mark_community_assistance(alert, g.current_user, notes=notes)
    except PermissionError as err:
        return jsonify({"erreur": str(err), "cle": "acces_refuse"}), 403

    return jsonify(serialize_alert_for_role(alert, "neighborhood_chief", g.current_user.id))
