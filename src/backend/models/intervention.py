"""Verified fire incident, firefighter intervention, and neighborhood chief models."""
from extensions import db
from models.auth import utcnow


class Incident(db.Model):
    """Verified or investigated fire incident separated from raw sensor risk."""

    __tablename__ = "incidents"

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), unique=True, nullable=False)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=False, index=True)
    status = db.Column(db.String(32), default="confirmed", nullable=False, index=True)
    confirmed_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    resolved_at = db.Column(db.DateTime, nullable=True)
    cause_category = db.Column(db.String(80), nullable=True)  # recorded during investigation only
    damage_summary = db.Column(db.Text, default="", nullable=False)
    casualties_reported = db.Column(db.Integer, default=0, nullable=False)
    investigated_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)

    alert = db.relationship("Alert", lazy="joined")
    quartier = db.relationship("Quartier", lazy="joined")


class Intervention(db.Model):
    """Firefighter emergency response workflow linked to an incident and alert."""

    __tablename__ = "interventions"

    id = db.Column(db.Integer, primary_key=True)
    incident_id = db.Column(db.Integer, db.ForeignKey("incidents.id"), nullable=False, index=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=False, index=True)
    firefighter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    status = db.Column(db.String(32), default="new", nullable=False, index=True)
    assigned_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    accepted_at = db.Column(db.DateTime, nullable=True)
    on_the_way_at = db.Column(db.DateTime, nullable=True)
    arrived_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    report = db.Column(db.Text, default="", nullable=False)


class ChiefAcknowledgment(db.Model):
    """Neighborhood chief receipt confirmation and community assistance record."""

    __tablename__ = "chief_acknowledgments"

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=False, index=True)
    chief_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    acknowledged_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    community_assistance_organized = db.Column(db.Boolean, default=False, nullable=False)
    community_assistance_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.String(300), default="", nullable=False)
