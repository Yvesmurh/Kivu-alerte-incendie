"""Geography models for Bukavu communes and neighborhoods (quartiers)."""
from extensions import db


class Commune(db.Model):
    """Administrative commune in Bukavu (e.g., Ibanda, Kadutu, Bagira)."""

    __tablename__ = "communes"

    id = db.Column(db.Integer, primary_key=True)
    nom = db.Column(db.String(80), unique=True, nullable=False)
    code = db.Column(db.String(32), unique=True, nullable=False)

    quartiers = db.relationship("Quartier", back_populates="commune_ref", lazy="select")

    def to_dict(self):
        return {"id": self.id, "nom": self.nom, "code": self.code}


class Quartier(db.Model):
    """Neighborhood within a commune, with centroid coordinates."""

    __tablename__ = "quartiers"
    __table_args__ = (
        db.UniqueConstraint("commune_id", "nom", name="uq_quartier_commune_nom"),
    )

    id = db.Column(db.Integer, primary_key=True)
    commune_id = db.Column(db.Integer, db.ForeignKey("communes.id"), nullable=False, index=True)
    nom = db.Column(db.String(80), nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)

    commune_ref = db.relationship("Commune", back_populates="quartiers", lazy="joined")

    @property
    def commune(self) -> str:
        return self.commune_ref.nom if self.commune_ref else ""

    def to_dict(self):
        return {
            "id": self.id,
            "nom": self.nom,
            "commune_id": self.commune_id,
            "commune": self.commune,
            "latitude": self.latitude,
            "longitude": self.longitude,
        }
