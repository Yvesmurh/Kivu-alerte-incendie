"""Internal and simulated SMS notification models."""
from extensions import db
from models.auth import utcnow


class Notification(db.Model):
    """Audit record of internal and simulated SMS emergency notifications."""

    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey("alerts.id"), nullable=True, index=True)
    recipient_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    recipient_role = db.Column(db.String(40), nullable=False)
    channel = db.Column(db.String(20), default="internal", nullable=False)  # internal, sms_sim
    recipient_contact_masked = db.Column(db.String(80), nullable=True)
    title = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    delivery_status = db.Column(db.String(24), default="sent_simulated", nullable=False)
    read_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
