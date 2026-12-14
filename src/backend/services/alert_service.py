"""Centralized alert management, serialization (privacy-aware), and incident lifecycle."""
import json
import logging
from typing import Optional

from flask import current_app

from extensions import db
from models import (
    Alert,
    AlertEvent,
    ChiefAcknowledgment,
    Household,
    Incident,
    Intervention,
    Quartier,
    Sensor,
    Vote,
    utcnow,
)
from services.notification_service import dispatch_alert_notifications
from services.realtime_service import broker

logger = logging.getLogger(__name__)

VALID_ALERT_STATUSES = {
    "new",
    "under_verification",
    "confirmed",
    "intervention_in_progress",
    "resolved",
    "false_alarm",
}


def record_alert_event(
    alert_id: int,
    event_type: str,
    actor_user_id: Optional[int] = None,
    payload: Optional[dict] = None,
):
    db.session.add(
        AlertEvent(
            alert_id=alert_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            payload_json=json.dumps(payload or {}, default=str),
        )
    )


def ensure_incident_and_intervention(alert: Alert) -> tuple[Incident, Intervention]:
    """Create a verified Incident and initial Firefighter Intervention if absent."""
    incident = Incident.query.filter_by(alert_id=alert.id).first()
    if incident is None:
        incident = Incident(
            alert_id=alert.id,
            quartier_id=alert.quartier_id,
            status="confirmed",
            confirmed_at=utcnow(),
        )
        db.session.add(incident)
        db.session.flush()

    intervention = Intervention.query.filter_by(incident_id=incident.id).first()
    if intervention is None:
        intervention = Intervention(
            incident_id=incident.id,
            alert_id=alert.id,
            status="new",
            assigned_at=utcnow(),
        )
        db.session.add(intervention)
        db.session.flush()

    return incident, intervention


def publish_alert_realtime(alert: Alert, event_type: str = "alert_updated"):
    quartier = alert.quartier or db.session.get(Quartier, alert.quartier_id)
    public_payload = {
        "id": alert.id,
        "quartier_id": alert.quartier_id,
        "quartier": quartier.nom if quartier else None,
        "commune": quartier.commune if quartier else None,
        "status": alert.status,
        "source": alert.source,
        "gravite": alert.gravite,
    }
    household = db.session.get(Household, alert.household_id) if alert.household_id else None
    broker.publish(
        event_type,
        public_payload,
        scope={
            "public": True,
            "quartier_id": alert.quartier_id,
            "household_id": alert.household_id,
            "user_id": household.head_user_id if household else None,
        },
    )


def serialize_alert_for_role(alert: Alert, role_code: str = "citizen", viewer_user_id: Optional[int] = None) -> dict:
    """Serialize an alert while strictly enforcing private data visibility per role."""
    quartier = alert.quartier or db.session.get(Quartier, alert.quartier_id)
    confirmations = Vote.query.filter_by(alerte_id=alert.id, type="confirmer").count()
    extinctions = Vote.query.filter_by(alerte_id=alert.id, type="eteint").count()
    incident = Incident.query.filter_by(alert_id=alert.id).first()
    intervention = (
        Intervention.query.filter_by(alert_id=alert.id).order_by(Intervention.id.desc()).first()
    )
    chief_ack = (
        ChiefAcknowledgment.query.filter_by(alert_id=alert.id)
        .order_by(ChiefAcknowledgment.id.desc())
        .first()
    )

    is_privileged = role_code in {"admin", "firefighter", "neighborhood_chief"}
    is_owner_household = (
        role_code == "household_head"
        and alert.household_id is not None
        and alert.household is not None
        and alert.household.head_user_id == viewer_user_id
    )
    include_private = is_privileged or is_owner_household

    if alert.fin is not None:
        statut_leg = "eteint"
    elif (
        alert.status in {"confirmed", "intervention_in_progress"}
        or confirmations >= current_app.config["CONFIRMATIONS_REQUISES"]
    ):
        statut_leg = "confirme"
    else:
        statut_leg = "signale"

    data = {
        "id": alert.id,
        "quartier_id": alert.quartier_id,
        "quartier": quartier.nom if quartier else None,
        "commune": quartier.commune if quartier else None,
        "latitude": alert.latitude if alert.latitude is not None else (quartier.latitude if quartier else None),
        "longitude": alert.longitude if alert.longitude is not None else (quartier.longitude if quartier else None),
        "source": alert.source,
        "status": alert.status,
        "statut": statut_leg,
        "gravite": alert.gravite,
        "description": alert.description,
        "confirmations": confirmations,
        "confirmations_requises": current_app.config["CONFIRMATIONS_REQUISES"],
        "extinctions": extinctions,
        "debut": alert.debut.isoformat() if alert.debut else None,
        "fin": alert.fin.isoformat() if alert.fin else None,
        "motif_fin": alert.motif_fin,
        "is_verified_incident": incident is not None,
        "intervention_status": intervention.status if intervention else None,
        "intervention_id": intervention.id if intervention else None,
        "chief_acknowledged": chief_ack is not None,
        "community_assistance_organized": bool(chief_ack and chief_ack.community_assistance_organized),
    }

    if include_private and alert.household_id:
        household = alert.household or db.session.get(Household, alert.household_id)
        if household:
            data["household"] = household.to_dict(include_private=True)
    if include_private and alert.sensor_id:
        sensor = alert.sensor or db.session.get(Sensor, alert.sensor_id)
        if sensor:
            data["sensor_device_id"] = sensor.device_id

    if incident and role_code in {"admin", "firefighter"}:
        data["incident"] = {
            "id": incident.id,
            "status": incident.status,
            "cause_category": incident.cause_category,
            "damage_summary": incident.damage_summary,
            "casualties_reported": incident.casualties_reported,
            "confirmed_at": incident.confirmed_at.isoformat() if incident.confirmed_at else None,
            "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
        }

    return data


def create_household_manual_alert(household: Household, user_id: int, gravite: str, description: str) -> Alert:
    """Create an immediate fire alert reported manually by a household head."""
    quartier = household.quartier or db.session.get(Quartier, household.quartier_id)
    alert = Alert(
        quartier_id=household.quartier_id,
        household_id=household.id,
        created_by_user_id=user_id,
        source="household",
        status="confirmed",
        gravite=gravite,
        description=description[:300],
        latitude=household.latitude if household.latitude is not None else (quartier.latitude if quartier else None),
        longitude=household.longitude if household.longitude is not None else (quartier.longitude if quartier else None),
    )
    db.session.add(alert)
    db.session.flush()

    record_alert_event(
        alert.id,
        "household_reported",
        actor_user_id=user_id,
        payload={"household_code": household.code, "gravite": gravite},
    )
    ensure_incident_and_intervention(alert)
    dispatch_alert_notifications(alert, event_label="Alerte manuelle ménage")
    db.session.commit()
    publish_alert_realtime(alert, "alert_created")
    return alert


def update_alert_status_by_authority(
    alert: Alert,
    new_status: str,
    actor_user_id: int,
    notes: str = "",
) -> Alert:
    """Verify, confirm, mark false alarm, or resolve an alert (admin/firefighter)."""
    if new_status not in VALID_ALERT_STATUSES:
        raise ValueError(f"Statut invalide: {new_status}")

    old_status = alert.status
    alert.status = new_status

    if new_status in {"confirmed", "intervention_in_progress"}:
        ensure_incident_and_intervention(alert)
        if old_status in {"new", "under_verification"}:
            dispatch_alert_notifications(alert, event_label="Alerte confirmée")
    elif new_status == "false_alarm":
        alert.fin = utcnow()
        alert.motif_fin = "false_alarm"
        incident = Incident.query.filter_by(alert_id=alert.id).first()
        if incident:
            incident.status = "false_alarm"
            incident.resolved_at = utcnow()
        intervention = Intervention.query.filter_by(alert_id=alert.id).order_by(Intervention.id.desc()).first()
        if intervention and intervention.status != "resolved":
            intervention.status = "resolved"
            intervention.resolved_at = utcnow()
            if notes:
                intervention.report = notes
    elif new_status == "resolved":
        alert.fin = utcnow()
        alert.motif_fin = "resolved"
        incident = Incident.query.filter_by(alert_id=alert.id).first()
        if incident:
            incident.status = "resolved"
            incident.resolved_at = utcnow()
        intervention = Intervention.query.filter_by(alert_id=alert.id).order_by(Intervention.id.desc()).first()
        if intervention and intervention.status != "resolved":
            intervention.status = "resolved"
            intervention.resolved_at = utcnow()
            if notes:
                intervention.report = notes

    record_alert_event(
        alert.id,
        "status_changed",
        actor_user_id=actor_user_id,
        payload={"from": old_status, "to": new_status, "notes": notes},
    )
    db.session.commit()
    publish_alert_realtime(alert, "alert_updated")
    return alert
