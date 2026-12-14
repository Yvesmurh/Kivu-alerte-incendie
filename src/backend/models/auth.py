"""Authentication and role-based access control models."""
from datetime import datetime, timezone

from extensions import db


def utcnow():
    """Return naive UTC datetime consistent with SQLite and portable to PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role(db.Model):
    """System user role for RBAC enforcement."""

    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), unique=True, nullable=False)
    label = db.Column(db.String(80), nullable=False)

    users = db.relationship("User", back_populates="role", lazy="select")

    def to_dict(self):
        return {"id": self.id, "code": self.code, "label": self.label}


class User(db.Model):
    """Registered platform user across all five supported roles."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True, index=True)
    phone = db.Column(db.String(32), unique=True, nullable=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    quartier_id = db.Column(db.Integer, db.ForeignKey("quartiers.id"), nullable=True, index=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    role = db.relationship("Role", back_populates="users", lazy="joined")
    quartier = db.relationship("Quartier", lazy="joined")
    firefighter_profile = db.relationship(
        "FirefighterProfile", back_populates="user", uselist=False, lazy="select"
    )

    @property
    def role_code(self) -> str:
        return self.role.code if self.role else "citizen"

    def to_dict(self):
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "role": self.role_code,
            "role_label": self.role.label if self.role else None,
            "quartier_id": self.quartier_id,
            "quartier": self.quartier.nom if self.quartier else None,
            "commune": self.quartier.commune if self.quartier else None,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class FirefighterProfile(db.Model):
    """Operational metadata for firefighter users and response teams."""

    __tablename__ = "firefighter_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    badge_number = db.Column(db.String(40), unique=True, nullable=False)
    station_name = db.Column(db.String(120), nullable=False)
    commune_id = db.Column(db.Integer, db.ForeignKey("communes.id"), nullable=True)
    availability_status = db.Column(db.String(24), default="available", nullable=False)

    user = db.relationship("User", back_populates="firefighter_profile")
    commune = db.relationship("Commune", lazy="joined")

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "badge_number": self.badge_number,
            "station_name": self.station_name,
            "commune_id": self.commune_id,
            "commune": self.commune.nom if self.commune else None,
            "availability_status": self.availability_status,
        }
