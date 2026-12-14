"""Application configuration loaded from environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    """Default configuration for development and hackathon demo."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-kivu-alerte-secret-change-in-prod")
    JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY", SECRET_KEY)
    JWT_ALGORITHM = "HS256"
    JWT_EXPIRATION_HOURS = int(os.environ.get("JWT_EXPIRATION_HOURS", "24"))

    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{(BASE_DIR / 'instance' / 'incendies.db').as_posix()}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "*")

    SEED_DEMO_DATA = _env_bool("SEED_DEMO_DATA", True)
    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")

    # Citizen reporting anti-abuse & lifecycle rules (preserved from original prototype)
    GRAVITES = ["petit", "moyen", "grave"]
    CONFIRMATIONS_REQUISES = int(os.environ.get("CONFIRMATIONS_REQUISES", "2"))
    EXTINCTIONS_REQUISES = int(os.environ.get("EXTINCTIONS_REQUISES", "2"))
    MAX_ALERTES_PAR_HEURE = int(os.environ.get("MAX_ALERTES_PAR_HEURE", "3"))
    MAX_VOTES_PAR_HEURE = int(os.environ.get("MAX_VOTES_PAR_HEURE", "20"))
    EXPIRATION_NON_CONFIRMEE_MIN = int(os.environ.get("EXPIRATION_NON_CONFIRMEE_MIN", "45"))
    EXPIRATION_CONFIRMEE_H = int(os.environ.get("EXPIRATION_CONFIRMEE_H", "6"))

    # Default IoT detection thresholds (configurable per sensor in DB)
    DEFAULT_SMOKE_THRESHOLD = float(os.environ.get("DEFAULT_SMOKE_THRESHOLD", "600"))
    DEFAULT_TEMP_THRESHOLD = float(os.environ.get("DEFAULT_TEMP_THRESHOLD", "55"))
    DEFAULT_GAS_THRESHOLD = float(os.environ.get("DEFAULT_GAS_THRESHOLD", "500"))
    DEFAULT_CONSECUTIVE_REQUIRED = int(os.environ.get("DEFAULT_CONSECUTIVE_REQUIRED", "2"))


class TestConfig(Config):
    """Configuration used during automated pytest runs."""

    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SECRET_KEY = "test-secret-key"
    JWT_SECRET_KEY = "test-jwt-secret-key"
    SEED_DEMO_DATA = True
