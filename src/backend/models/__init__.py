"""Database model registry."""
from models.alert import Alert, AlertEvent, CitizenReport, Vote
from models.auth import FirefighterProfile, Role, User, utcnow
from models.geography import Commune, Quartier
from models.household import EmergencyService, Household
from models.intervention import ChiefAcknowledgment, Incident, Intervention
from models.notification import Notification
from models.sensor import Sensor, SensorReading

Alerte = Alert  # Backward-compatible alias for legacy imports

__all__ = [
    "Alert",
    "Alerte",
    "AlertEvent",
    "ChiefAcknowledgment",
    "CitizenReport",
    "Commune",
    "EmergencyService",
    "FirefighterProfile",
    "Household",
    "Incident",
    "Intervention",
    "Notification",
    "Quartier",
    "Role",
    "Sensor",
    "SensorReading",
    "User",
    "Vote",
    "utcnow",
]
