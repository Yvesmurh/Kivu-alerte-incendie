"""IoT sensor management, telemetry ingestion, and software simulator routes."""
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import Household, Sensor, SensorReading
from services.auth_service import require_roles
from services.detection_service import ingest_sensor_reading
from services.simulator_service import SCENARIOS, run_simulation

sensors_bp = Blueprint("sensors", __name__, url_prefix="/api")


def _serialize_sensor(sensor: Sensor, include_private_household: bool = True) -> dict:
    latest = (
        SensorReading.query.filter_by(sensor_id=sensor.id)
        .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
        .first()
    )
    payload = {
        "id": sensor.id,
        "device_id": sensor.device_id,
        "household_id": sensor.household_id,
        "quartier_id": sensor.quartier_id,
        "quartier": sensor.quartier.nom if sensor.quartier else None,
        "commune": sensor.quartier.commune if sensor.quartier else None,
        "status": sensor.status,
        "smoke_threshold": sensor.smoke_threshold,
        "temp_threshold": sensor.temp_threshold,
        "gas_threshold": sensor.gas_threshold,
        "consecutive_required": sensor.consecutive_required,
        "last_seen_at": sensor.last_seen_at.isoformat() if sensor.last_seen_at else None,
        "latest_reading": {
            "temperature": latest.temperature,
            "smoke_level": latest.smoke_level,
            "gas_level": latest.gas_level,
            "risk_level": latest.risk_level,
            "recorded_at": latest.recorded_at.isoformat(),
        }
        if latest
        else None,
    }
    if include_private_household and sensor.household:
        payload["household"] = sensor.household.to_dict(include_private=True)
    return payload


@sensors_bp.get("/sensors")
@require_roles("admin", "firefighter", "household_head")
def list_sensors():
    user = g.current_user
    query = Sensor.query
    if user.role_code == "household_head":
        hh_ids = [h.id for h in Household.query.filter_by(head_user_id=user.id).all()]
        query = query.filter(Sensor.household_id.in_(hh_ids)) if hh_ids else query.filter(False)
    sensors = query.order_by(Sensor.id.asc()).all()
    return jsonify([_serialize_sensor(s) for s in sensors])


@sensors_bp.post("/sensors")
@require_roles("admin")
def register_sensor():
    data = request.get_json(silent=True) or {}
    device_id = str(data.get("device_id") or "").strip().upper()
    household_id = data.get("household_id")

    if not device_id or len(device_id) < 3:
        return jsonify({"erreur": "Identifiant capteur requis.", "cle": "device_id_invalide"}), 400

    household = (
        db.session.get(Household, household_id) if isinstance(household_id, int) else None
    )
    if household is None:
        return jsonify({"erreur": "Ménage introuvable.", "cle": "menage_introuvable"}), 404

    sensor = Sensor(
        device_id=device_id[:64],
        household_id=household.id,
        quartier_id=household.quartier_id,
        status=str(data.get("status") or "active"),
        smoke_threshold=float(
            data.get("smoke_threshold", current_app.config["DEFAULT_SMOKE_THRESHOLD"])
        ),
        temp_threshold=float(
            data.get("temp_threshold", current_app.config["DEFAULT_TEMP_THRESHOLD"])
        ),
        gas_threshold=float(
            data.get("gas_threshold", current_app.config["DEFAULT_GAS_THRESHOLD"])
        ),
        consecutive_required=max(
            1, int(data.get("consecutive_required", current_app.config["DEFAULT_CONSECUTIVE_REQUIRED"]))
        ),
    )
    db.session.add(sensor)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"erreur": "Ce device_id est déjà enregistré.", "cle": "capteur_existant"}), 409

    return jsonify(_serialize_sensor(sensor)), 201


@sensors_bp.patch("/sensors/<int:sensor_id>")
@require_roles("admin")
def update_sensor(sensor_id):
    sensor = db.session.get(Sensor, sensor_id)
    if sensor is None:
        return jsonify({"erreur": "Capteur introuvable.", "cle": "capteur_introuvable"}), 404

    data = request.get_json(silent=True) or {}
    if "status" in data and data["status"] in {"active", "offline", "maintenance", "fault"}:
        sensor.status = data["status"]
    if "smoke_threshold" in data:
        sensor.smoke_threshold = float(data["smoke_threshold"])
    if "temp_threshold" in data:
        sensor.temp_threshold = float(data["temp_threshold"])
    if "gas_threshold" in data:
        sensor.gas_threshold = float(data["gas_threshold"])
    if "consecutive_required" in data:
        sensor.consecutive_required = max(1, int(data["consecutive_required"]))

    db.session.commit()
    return jsonify(_serialize_sensor(sensor))


@sensors_bp.get("/sensors/<int:sensor_id>/readings")
@require_roles("admin", "firefighter", "household_head")
def list_sensor_readings(sensor_id):
    sensor = db.session.get(Sensor, sensor_id)
    if sensor is None:
        return jsonify({"erreur": "Capteur introuvable.", "cle": "capteur_introuvable"}), 404

    if g.current_user.role_code == "household_head":
        hh = db.session.get(Household, sensor.household_id)
        if hh is None or hh.head_user_id != g.current_user.id:
            return jsonify({"erreur": "Accès refusé.", "cle": "acces_refuse"}), 403

    limit = min(100, max(1, int(request.args.get("limit", 30))))
    readings = (
        SensorReading.query.filter_by(sensor_id=sensor.id)
        .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
        .limit(limit)
        .all()
    )
    return jsonify([
        {
            "id": r.id,
            "temperature": r.temperature,
            "smoke_level": r.smoke_level,
            "gas_level": r.gas_level,
            "risk_level": r.risk_level,
            "recorded_at": r.recorded_at.isoformat(),
        }
        for r in readings
    ])


@sensors_bp.post("/sensors/readings")
def receive_sensor_reading():
    """Ingest telemetry from physical IoT hardware or software simulator."""
    data = request.get_json(silent=True) or {}
    device_id = str(data.get("device_id") or "").strip().upper()
    if not device_id:
        return jsonify({"erreur": "device_id requis.", "cle": "device_id_requis"}), 400

    try:
        temperature = float(data["temperature"])
        smoke_level = float(data["smoke_level"])
        gas_level = float(data["gas_level"])
    except (KeyError, TypeError, ValueError):
        return jsonify({
            "erreur": "Les valeurs numériques temperature, smoke_level et gas_level sont requises.",
            "cle": "mesures_invalides",
        }), 400

    if temperature < -30 or temperature > 1200 or smoke_level < 0 or gas_level < 0:
        return jsonify({
            "erreur": "Mesures hors plage réaliste.",
            "cle": "mesures_hors_plage",
        }), 400

    try:
        result = ingest_sensor_reading(
            device_id=device_id,
            temperature=temperature,
            smoke_level=smoke_level,
            gas_level=gas_level,
            sensor_status=data.get("sensor_status"),
        )
    except LookupError:
        return jsonify({"erreur": "Capteur non enregistré.", "cle": "capteur_introuvable"}), 404

    return jsonify(result), 201


@sensors_bp.post("/simulator/trigger")
@require_roles("admin", "firefighter", "household_head")
def trigger_simulator():
    """Run a software sensor simulation (NORMAL, WARNING, or DANGER)."""
    data = request.get_json(silent=True) or {}
    device_id = str(data.get("device_id") or "SENSOR-001").strip().upper()
    scenario = str(data.get("scenario") or "NORMAL").strip().upper()
    steps = int(data.get("steps", 1))

    if scenario not in SCENARIOS:
        return jsonify({
            "erreur": f"Scénario invalide. Valeurs autorisées: {', '.join(SCENARIOS)}",
            "cle": "scenario_invalide",
        }), 400

    sensor = Sensor.query.filter_by(device_id=device_id).first()
    if sensor is None:
        return jsonify({"erreur": "Capteur introuvable.", "cle": "capteur_introuvable"}), 404

    if g.current_user.role_code == "household_head":
        hh = db.session.get(Household, sensor.household_id)
        if hh is None or hh.head_user_id != g.current_user.id:
            return jsonify({"erreur": "Accès refusé pour ce capteur.", "cle": "acces_refuse"}), 403

    result = run_simulation(device_id=device_id, scenario=scenario, steps=steps)
    return jsonify(result), 201
