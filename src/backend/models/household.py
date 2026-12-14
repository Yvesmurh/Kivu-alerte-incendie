"""Household and emergency service directory models."""
from extensions import db
from models.auth import utcnow


class Household(db.Model):
    """Registered household associated with a Bukavu neighborhood."""

    __tablename__ = "households"

    id = db.Column(db.Integer, primary_key=True)
    head_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=False, index=True)
    code = db.Column(db.String(32), unique=True, nullable=False)
    address_label = db.Column(db.String(200), nullable=False)
    contact_phone = db.Column(db.String(32), nullable=False)
    occupants_count = db.Column(db.Integer, default=1, nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    is_verified = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    head_user = db.relationship("User", lazy="joined")
    quartier = db.relationship("Quartier", lazy="joined")

    def to_dict(self, include_private: bool = False):
        data = {
            "id": self.id,
            "code": self.code,
            "quartier_id": self.quartier_id,
            "quartier": self.quartier.nom if self.quartier else None,
            "commune": self.quartier.commune if self.quartier else None,
            "is_verified": self.is_verified,
        }
        if include_private:
            data.update({
                "head_user_id": self.head_user_id,
                "head_name": self.head_user.full_name if self.head_user else None,
                "address_label": self.address_label,
                "contact_phone": self.contact_phone,
                "occupants_count": self.occupants_count,
                "latitude": self.latitude,
                "longitude": self.longitude,
                "created_at": self.created_at.isoformat() if self.created_at else None,
            })
        return data


class EmergencyService(db.Model):
    """Admin-managed emergency contact directory (replaces hardcoded numbers)."""

    __tablename__ = "emergency_services"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    service_type = db.Column(db.String(40), nullable=False)  # fire, medical, police, civil_protection
    phone = db.Column(db.String(64), nullable=False)
    commune_id = db.Column(db.Integer, db.ForeignKey("communes.id"), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    display_order = db.Column(db.Integer, default=0, nullable=False)

    commune = db.relationship("Commune", lazy="joined")

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "service_type": self.service_type,
            "phone": self.phone,
            "commune_id": self.commune_id,
            "commune": self.commune.nom if self.commune else None,
            "is_active": self.is_active,
            "display_order": self.display_order,
        }
