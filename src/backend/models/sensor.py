"""IoT sensor and sensor reading models."""
from extensions import db
from models.auth import utcnow


class Sensor(db.Model):
    """Registered fire-detection IoT sensor assigned to a household."""

    __tablename__ = "sensors"

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    household_id = db.Column(db.Integer, db.ForeignKey("households.id"), nullable=False, index=True)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=False, index=True)
    status = db.Column(db.String(24), default="active", nullable=False)  # active, offline, maintenance, fault
    smoke_threshold = db.Column(db.Float, default=600.0, nullable=False)
    temp_threshold = db.Column(db.Float, default=55.0, nullable=False)
    gas_threshold = db.Column(db.Float, default=500.0, nullable=False)
    consecutive_required = db.Column(db.Integer, default=2, nullable=False)
    last_seen_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    household = db.relationship("Household", lazy="joined")
    quartier = db.relationship("Quartier", lazy="joined")


class SensorReading(db.Model):
    """Time-series telemetry record ingested from physical or simulated sensors."""

    __tablename__ = "sensor_readings"

    id = db.Column(db.Integer, primary_key=True)
    sensor_id = db.Column(db.Integer, db.ForeignKey("sensors.id"), nullable=False, index=True)
    temperature = db.Column(db.Float, nullable=False)
    smoke_level = db.Column(db.Float, nullable=False)
    gas_level = db.Column(db.Float, nullable=False)
    risk_level = db.Column(db.String(20), default="normal", nullable=False)  # normal, warning, danger
    recorded_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)

    sensor = db.relationship("Sensor", lazy="select")
