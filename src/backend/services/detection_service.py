"""IoT reading evaluation, configurable thresholds, and automated fire detection."""
import logging
from typing import Optional

from extensions import db
from models import Alert, Household, Quartier, Sensor, SensorReading, utcnow
from services.alert_service import (
    ensure_incident_and_intervention,
    publish_alert_realtime,
    record_alert_event,
)
from services.notification_service import dispatch_alert_notifications
from services.realtime_service import broker

logger = logging.getLogger(__name__)


def classify_reading(sensor: Sensor, temperature: float, smoke_level: float, gas_level: float) -> str:
    """Evaluate reading against sensor-specific configurable thresholds."""
    if (
        temperature >= sensor.temp_threshold
        or smoke_level >= sensor.smoke_threshold
        or gas_level >= sensor.gas_threshold
    ):
        return "danger"

    if (
        temperature >= sensor.temp_threshold * 0.75
        or smoke_level >= sensor.smoke_threshold * 0.65
        or gas_level >= sensor.gas_threshold * 0.65
    ):
        return "warning"

    return "normal"


def _consecutive_danger_count(sensor_id: int, limit: int) -> int:
    recent = (
        SensorReading.query.filter_by(sensor_id=sensor_id)
        .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
        .limit(max(1, limit))
        .all()
    )
    count = 0
    for r in recent:
        if r.risk_level == "danger":
            count += 1
        else:
            break
    return count


def ingest_sensor_reading(
    *,
    device_id: str,
    temperature: float,
    smoke_level: float,
    gas_level: float,
    sensor_status: Optional[str] = None,
    recorded_at=None,
) -> dict:
    """Persist sensor telemetry, evaluate fire risk, and trigger alerts/notifications."""
    sensor = Sensor.query.filter_by(device_id=device_id).first()
    if sensor is None:
        raise LookupError("Capteur introuvable.")

    now = recorded_at or utcnow()
    risk_level = classify_reading(sensor, temperature, smoke_level, gas_level)

    if sensor_status in {"active", "offline", "maintenance", "fault"}:
        sensor.status = sensor_status
    elif sensor.status == "offline":
        sensor.status = "active"
    sensor.last_seen_at = now

    reading = SensorReading(
        sensor_id=sensor.id,
        temperature=temperature,
        smoke_level=smoke_level,
        gas_level=gas_level,
        risk_level=risk_level,
        recorded_at=now,
    )
    db.session.add(reading)
    db.session.flush()

    household = db.session.get(Household, sensor.household_id)
    quartier = db.session.get(Quartier, sensor.quartier_id)

    consecutive_danger = _consecutive_danger_count(sensor.id, sensor.consecutive_required)
    active_alert = Alert.query.filter_by(sensor_id=sensor.id, fin=None).first()

    alert_action = "none"
    alert_obj = active_alert

    if risk_level == "danger":
        is_verified_critical = consecutive_danger >= max(1, sensor.consecutive_required)
        desc = (
            f"Détection capteur {sensor.device_id}: "
            f"temp={temperature:.1f}°C, fumée={smoke_level:.0f}, gaz={gas_level:.0f}"
        )

        if active_alert is None:
            initial_status = "confirmed" if is_verified_critical else "under_verification"
            initial_gravite = "grave" if is_verified_critical else "moyen"
            alert_obj = Alert(
                quartier_id=sensor.quartier_id,
                household_id=sensor.household_id,
                sensor_id=sensor.id,
                source="sensor",
                status=initial_status,
                gravite=initial_gravite,
                description=desc[:300],
                latitude=(
                    household.latitude
                    if household and household.latitude is not None
                    else (quartier.latitude if quartier else None)
                ),
                longitude=(
                    household.longitude
                    if household and household.longitude is not None
                    else (quartier.longitude if quartier else None)
                ),
            )
            db.session.add(alert_obj)
            db.session.flush()
            record_alert_event(
                alert_obj.id,
                "sensor_risk_detected" if not is_verified_critical else "sensor_critical_alert",
                payload={
                    "device_id": sensor.device_id,
                    "temperature": temperature,
                    "smoke_level": smoke_level,
                    "gas_level": gas_level,
                    "consecutive_danger": consecutive_danger,
                    "consecutive_required": sensor.consecutive_required,
                },
            )
            if is_verified_critical:
                ensure_incident_and_intervention(alert_obj)
                dispatch_alert_notifications(
                    alert_obj, event_label="Alerte critique capteur IoT"
                )
                alert_action = "critical_alert_generated"
            else:
                alert_action = "risk_detected_under_verification"
        else:
            # Escalate an existing under_verification sensor alert once consecutive threshold is met
            if is_verified_critical and active_alert.status in {"new", "under_verification"}:
                active_alert.status = "confirmed"
                active_alert.gravite = "grave"
                active_alert.description = desc[:300]
                record_alert_event(
                    active_alert.id,
                    "sensor_confirmed_consecutive",
                    payload={
                        "device_id": sensor.device_id,
                        "consecutive_danger": consecutive_danger,
                    },
                )
                ensure_incident_and_intervention(active_alert)
                dispatch_alert_notifications(
                    active_alert, event_label="Alerte critique capteur IoT"
                )
                alert_action = "escalated_to_confirmed_alert"
            else:
                alert_action = "active_alert_updated"

    db.session.commit()

    # Broadcast live telemetry update to authorized watchers
    broker.publish(
        "sensor_reading",
        {
            "sensor_id": sensor.id,
            "device_id": sensor.device_id,
            "household_id": sensor.household_id,
            "quartier_id": sensor.quartier_id,
            "temperature": temperature,
            "smoke_level": smoke_level,
            "gas_level": gas_level,
            "risk_level": risk_level,
            "consecutive_danger": consecutive_danger,
            "recorded_at": reading.recorded_at.isoformat(),
        },
        scope={
            "roles": {"admin", "firefighter", "household_head"},
            "household_id": sensor.household_id,
            "user_id": household.head_user_id if household else None,
        },
    )

    if alert_obj is not None and alert_action in {
        "critical_alert_generated",
        "risk_detected_under_verification",
        "escalated_to_confirmed_alert",
    }:
        publish_alert_realtime(
            alert_obj,
            "alert_created" if alert_action != "escalated_to_confirmed_alert" else "alert_updated",
        )

    return {
        "reading": {
            "id": reading.id,
            "sensor_id": sensor.id,
            "device_id": sensor.device_id,
            "temperature": reading.temperature,
            "smoke_level": reading.smoke_level,
            "gas_level": reading.gas_level,
            "risk_level": reading.risk_level,
            "recorded_at": reading.recorded_at.isoformat(),
        },
        "evaluation": {
            "risk_level": risk_level,
            "consecutive_danger": consecutive_danger,
            "consecutive_required": sensor.consecutive_required,
            "alert_action": alert_action,
            "alert_id": alert_obj.id if alert_obj else None,
            "alert_status": alert_obj.status if alert_obj else None,
            "is_verified_incident": bool(
                alert_obj and alert_obj.status in {"confirmed", "intervention_in_progress"}
            ),
        },
    }
