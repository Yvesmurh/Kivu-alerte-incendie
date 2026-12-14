"""Emergency intervention and neighborhood chief coordination services."""
import logging
from typing import Optional

from extensions import db
from models import (
    Alert,
    ChiefAcknowledgment,
    Household,
    Incident,
    Intervention,
    Quartier,
    User,
    utcnow,
)
from services.alert_service import publish_alert_realtime, record_alert_event
from services.realtime_service import broker

logger = logging.getLogger(__name__)

INTERVENTION_STATUSES = ("new", "accepted", "rejected", "on_the_way", "arrived", "resolved")
ALLOWED_TRANSITIONS = {
    "new": {"accepted", "rejected"},
    "accepted": {"on_the_way", "arrived", "resolved", "rejected"},
    "on_the_way": {"arrived", "resolved"},
    "arrived": {"resolved"},
    "rejected": {"accepted"},
    "resolved": set(),
}

FIRE_CAUSE_CATEGORIES = [
    "electrical_fault",
    "cooking_gas_charcoal",
    "candle_open_flame",
    "flammable_storage",
    "arson_suspected",
    "unknown_under_investigation",
    "other",
]


def serialize_intervention(intervention: Intervention) -> dict:
    alert = db.session.get(Alert, intervention.alert_id)
    incident = db.session.get(Incident, intervention.incident_id)
    quartier = db.session.get(Quartier, alert.quartier_id) if alert else None
    household = (
        db.session.get(Household, alert.household_id)
        if alert and alert.household_id
        else None
    )
    firefighter = (
        db.session.get(User, intervention.firefighter_id)
        if intervention.firefighter_id
        else None
    )
    chief_ack = (
        ChiefAcknowledgment.query.filter_by(alert_id=intervention.alert_id)
        .order_by(ChiefAcknowledgment.id.desc())
        .first()
    )

    return {
        "id": intervention.id,
        "incident_id": intervention.incident_id,
        "alert_id": intervention.alert_id,
        "firefighter_id": intervention.firefighter_id,
        "firefighter_name": firefighter.full_name if firefighter else None,
        "status": intervention.status,
        "assigned_at": intervention.assigned_at.isoformat() if intervention.assigned_at else None,
        "accepted_at": intervention.accepted_at.isoformat() if intervention.accepted_at else None,
        "on_the_way_at": intervention.on_the_way_at.isoformat() if intervention.on_the_way_at else None,
        "arrived_at": intervention.arrived_at.isoformat() if intervention.arrived_at else None,
        "resolved_at": intervention.resolved_at.isoformat() if intervention.resolved_at else None,
        "report": intervention.report,
        "location": {
            "quartier_id": alert.quartier_id if alert else None,
            "quartier": quartier.nom if quartier else None,
            "commune": quartier.commune if quartier else None,
            "latitude": (
                alert.latitude if alert and alert.latitude is not None
                else (quartier.latitude if quartier else None)
            ),
            "longitude": (
                alert.longitude if alert and alert.longitude is not None
                else (quartier.longitude if quartier else None)
            ),
        },
        "alert": {
            "source": alert.source if alert else None,
            "gravite": alert.gravite if alert else None,
            "status": alert.status if alert else None,
            "description": alert.description if alert else None,
            "debut": alert.debut.isoformat() if alert and alert.debut else None,
        },
        "household": household.to_dict(include_private=True) if household else None,
        "incident": {
            "id": incident.id,
            "status": incident.status,
            "cause_category": incident.cause_category,
            "damage_summary": incident.damage_summary,
            "casualties_reported": incident.casualties_reported,
        }
        if incident
        else None,
        "chief_status": {
            "acknowledged": chief_ack is not None,
            "acknowledged_at": chief_ack.acknowledged_at.isoformat() if chief_ack else None,
            "community_assistance_organized": bool(
                chief_ack and chief_ack.community_assistance_organized
            ),
            "community_assistance_at": (
                chief_ack.community_assistance_at.isoformat()
                if chief_ack and chief_ack.community_assistance_at
                else None
            ),
            "notes": chief_ack.notes if chief_ack else "",
        },
    }


def accept_intervention(intervention: Intervention, firefighter_user: User) -> Intervention:
    if intervention.status not in {"new", "rejected"}:
        raise ValueError("Cette intervention a déjà été prise en charge.")

    now = utcnow()
    intervention.firefighter_id = firefighter_user.id
    intervention.status = "accepted"
    intervention.accepted_at = now

    alert = db.session.get(Alert, intervention.alert_id)
    if alert and alert.status in {"new", "under_verification", "confirmed"}:
        alert.status = "intervention_in_progress"

    record_alert_event(
        intervention.alert_id,
        "intervention_accepted",
        actor_user_id=firefighter_user.id,
        payload={"intervention_id": intervention.id, "firefighter": firefighter_user.full_name},
    )
    db.session.commit()
    _broadcast_intervention_update(intervention, alert)
    return intervention


def reject_intervention(
    intervention: Intervention, firefighter_user: User, reason: str = ""
) -> Intervention:
    if intervention.status == "resolved":
        raise ValueError("Impossible de rejeter une intervention déjà résolue.")

    intervention.firefighter_id = firefighter_user.id
    intervention.status = "rejected"
    if reason:
        intervention.report = reason[:500]

    record_alert_event(
        intervention.alert_id,
        "intervention_rejected",
        actor_user_id=firefighter_user.id,
        payload={"intervention_id": intervention.id, "reason": reason},
    )
    db.session.commit()
    alert = db.session.get(Alert, intervention.alert_id)
    _broadcast_intervention_update(intervention, alert)
    return intervention


def update_intervention_status(
    intervention: Intervention,
    new_status: str,
    firefighter_user: User,
    *,
    report: Optional[str] = None,
    cause_category: Optional[str] = None,
    damage_summary: Optional[str] = None,
    casualties_reported: Optional[int] = None,
) -> Intervention:
    if new_status not in INTERVENTION_STATUSES:
        raise ValueError("Statut d'intervention invalide.")
    if new_status not in ALLOWED_TRANSITIONS.get(intervention.status, set()) and new_status != intervention.status:
        raise ValueError(
            f"Transition non autorisée de '{intervention.status}' vers '{new_status}'."
        )

    now = utcnow()
    if intervention.firefighter_id is None:
        intervention.firefighter_id = firefighter_user.id

    intervention.status = new_status
    if new_status == "accepted" and intervention.accepted_at is None:
        intervention.accepted_at = now
    elif new_status == "on_the_way" and intervention.on_the_way_at is None:
        if intervention.accepted_at is None:
            intervention.accepted_at = now
        intervention.on_the_way_at = now
    elif new_status == "arrived" and intervention.arrived_at is None:
        if intervention.accepted_at is None:
            intervention.accepted_at = now
        intervention.arrived_at = now
    elif new_status == "resolved":
        if intervention.accepted_at is None:
            intervention.accepted_at = now
        intervention.resolved_at = now

    if report is not None:
        intervention.report = str(report).strip()[:2000]

    alert = db.session.get(Alert, intervention.alert_id)
    incident = db.session.get(Incident, intervention.incident_id)

    if new_status in {"accepted", "on_the_way", "arrived"} and alert:
        alert.status = "intervention_in_progress"
    elif new_status == "resolved":
        if alert:
            alert.status = "resolved"
            alert.fin = now
            alert.motif_fin = "resolved"
        if incident:
            incident.status = "resolved"
            incident.resolved_at = now
            incident.investigated_by_user_id = firefighter_user.id

    if incident:
        if cause_category is not None:
            cleaned_cause = str(cause_category).strip()
            if cleaned_cause and cleaned_cause not in FIRE_CAUSE_CATEGORIES:
                raise ValueError("Catégorie de cause invalide.")
            incident.cause_category = cleaned_cause or None
        if damage_summary is not None:
            incident.damage_summary = str(damage_summary).strip()[:2000]
        if casualties_reported is not None:
            incident.casualties_reported = max(0, int(casualties_reported))

    record_alert_event(
        intervention.alert_id,
        f"intervention_{new_status}",
        actor_user_id=firefighter_user.id,
        payload={
            "intervention_id": intervention.id,
            "status": new_status,
            "cause_category": incident.cause_category if incident else None,
        },
    )
    db.session.commit()
    _broadcast_intervention_update(intervention, alert)
    return intervention


def acknowledge_alert_as_chief(alert: Alert, chief_user: User, notes: str = "") -> ChiefAcknowledgment:
    if chief_user.quartier_id != alert.quartier_id:
        raise PermissionError("Cette alerte n'appartient pas à votre quartier.")

    ack = ChiefAcknowledgment.query.filter_by(
        alert_id=alert.id, chief_user_id=chief_user.id
    ).first()
    if ack is None:
        ack = ChiefAcknowledgment(
            alert_id=alert.id,
            chief_user_id=chief_user.id,
            acknowledged_at=utcnow(),
            notes=notes[:300],
        )
        db.session.add(ack)
        record_alert_event(
            alert.id,
            "chief_acknowledged",
            actor_user_id=chief_user.id,
            payload={"chief": chief_user.full_name, "notes": notes[:300]},
        )
        db.session.commit()
        publish_alert_realtime(alert, "chief_updated")
    return ack


def mark_community_assistance(alert: Alert, chief_user: User, notes: str = "") -> ChiefAcknowledgment:
    if chief_user.quartier_id != alert.quartier_id:
        raise PermissionError("Cette alerte n'appartient pas à votre quartier.")

    ack = ChiefAcknowledgment.query.filter_by(
        alert_id=alert.id, chief_user_id=chief_user.id
    ).first()
    now = utcnow()
    if ack is None:
        ack = ChiefAcknowledgment(
            alert_id=alert.id,
            chief_user_id=chief_user.id,
            acknowledged_at=now,
        )
        db.session.add(ack)

    ack.community_assistance_organized = True
    ack.community_assistance_at = now
    if notes:
        ack.notes = notes[:300]

    record_alert_event(
        alert.id,
        "community_assistance_organized",
        actor_user_id=chief_user.id,
        payload={"chief": chief_user.full_name, "notes": ack.notes},
    )
    db.session.commit()
    publish_alert_realtime(alert, "chief_updated")
    return ack


def _broadcast_intervention_update(intervention: Intervention, alert: Optional[Alert]):
    if alert:
        publish_alert_realtime(alert, "intervention_updated")
    broker.publish(
        "intervention_updated",
        {
            "intervention_id": intervention.id,
            "alert_id": intervention.alert_id,
            "status": intervention.status,
            "quartier_id": alert.quartier_id if alert else None,
        },
        scope={
            "roles": {"admin", "firefighter", "neighborhood_chief"},
            "quartier_id": alert.quartier_id if alert else None,
        },
    )
