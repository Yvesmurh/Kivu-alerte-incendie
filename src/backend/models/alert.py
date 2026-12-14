"""Alert, citizen report, vote, and timeline event models."""
from extensions import db
from models.auth import utcnow


class Alert(db.Model):
    """Centralized fire alert originating from a sensor, household, or citizen."""

    __tablename__ = "alerts"

    id = db.Column(db.Integer, primary_key=True)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=False, index=True)
    household_id = db.Column(db.Integer, db.ForeignKey("households.id"), nullable=True, index=True)
    sensor_id = db.Column(db.Integer, db.ForeignKey("sensors.id"), nullable=True, index=True)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    appareil = db.Column(db.String(64), nullable=True, index=True)

    source = db.Column(db.String(20), default="citizen", nullable=False)  # citizen, sensor, household
    status = db.Column(db.String(32), default="new", nullable=False, index=True)
    gravite = db.Column(db.String(20), default="moyen", nullable=False)
    description = db.Column(db.String(300), default="", nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)

    debut = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    fin = db.Column(db.DateTime, nullable=True, index=True)
    motif_fin = db.Column(db.String(32), nullable=True)  # eteint, annule, expire, resolved, false_alarm

    quartier = db.relationship("Quartier", lazy="joined")
    household = db.relationship("Household", lazy="select")
    sensor = db.relationship("Sensor", lazy="select")


class CitizenReport(db.Model):
    """Individual citizen report linked to an alert."""

    __tablename__ = "citizen_reports"

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    appareil = db.Column(db.String(64), nullable=True)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=False)
    gravite = db.Column(db.String(20), nullable=False)
    description = db.Column(db.String(300), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class Vote(db.Model):
    """Citizen confirmation or extinction vote (preserves anti-abuse constraints)."""

    __tablename__ = "votes"
    __table_args__ = (
        db.UniqueConstraint("alerte_id", "appareil", "type", name="uq_vote_alerte_appareil_type"),
    )

    id = db.Column(db.Integer, primary_key=True)
    alerte_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    appareil = db.Column(db.String(64), nullable=False, index=True)
    type = db.Column(db.String(20), nullable=False)  # confirmer or eteint
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)


class AlertEvent(db.Model):
    """Structured audit/timeline event for an alert."""

    __tablename__ = "alert_events"

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=False, index=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    event_type = db.Column(db.String(40), nullable=False)
    payload_json = db.Column(db.Text, default="{}", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
