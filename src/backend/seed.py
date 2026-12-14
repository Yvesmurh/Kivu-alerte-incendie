"""Idempotent seed helpers for Bukavu geography, roles, and clearly marked demo data."""
import logging

from extensions import db
from models import (
    Commune,
    EmergencyService,
    FirefighterProfile,
    Household,
    Quartier,
    Role,
    Sensor,
    User,
)
from services.auth_service import ROLE_DEFINITIONS, hash_password

logger = logging.getLogger(__name__)

COMMUNES = [
    ("Ibanda", "IBANDA"),
    ("Kadutu", "KADUTU"),
    ("Bagira", "BAGIRA"),
]

# 13 Bukavu neighborhoods from the initial prototype: (nom, commune, latitude, longitude)
# Note: positions for Kasali, Nkafu, Kasha, Lumumba, Kajangu and Nyalukemba are approximate.
QUARTIERS = [
    ("Ndendere", "Ibanda", -2.5022, 28.8611),
    ("Nyalukemba", "Ibanda", -2.4990, 28.8775),
    ("Panzi", "Ibanda", -2.5302, 28.8546),
    ("Cimpunda", "Kadutu", -2.5122, 28.8430),
    ("Kajangu", "Kadutu", -2.5093, 28.8413),
    ("Kasali", "Kadutu", -2.5155, 28.8524),
    ("Mosala", "Kadutu", -2.5226, 28.8487),
    ("Nkafu", "Kadutu", -2.4948, 28.8415),
    ("Nyakaliba", "Kadutu", -2.5080, 28.8458),
    ("Nyamugo", "Kadutu", -2.5136, 28.8543),
    ("Kasha", "Bagira", -2.4993, 28.8357),
    ("Lumumba", "Bagira", -2.4683, 28.8316),
    ("Nyakavogo", "Bagira", -2.4790, 28.8185),
]

DEMO_PASSWORD = "DemoPassword2026!"


def seed_base_data():
    """Ensure roles, Bukavu communes, and the 13 quartiers exist."""
    for code, label in ROLE_DEFINITIONS:
        role = Role.query.filter_by(code=code).first()
        if role is None:
            db.session.add(Role(code=code, label=label))
        else:
            role.label = label
    db.session.flush()

    commune_map = {}
    for nom, code in COMMUNES:
        commune = Commune.query.filter_by(nom=nom).first()
        if commune is None:
            commune = Commune(nom=nom, code=code)
            db.session.add(commune)
            db.session.flush()
        commune_map[nom] = commune

    for nom, commune_nom, lat, lon in QUARTIERS:
        commune = commune_map[commune_nom]
        quartier = Quartier.query.filter_by(commune_id=commune.id, nom=nom).first()
        if quartier is None:
            db.session.add(
                Quartier(commune_id=commune.id, nom=nom, latitude=lat, longitude=lon)
            )
        else:
            quartier.latitude = lat
            quartier.longitude = lon

    db.session.commit()


def _get_or_create_demo_user(role_code, full_name, email, phone, quartier=None):
    existing = User.query.filter_by(email=email).first()
    if existing is not None:
        return existing

    role = Role.query.filter_by(code=role_code).one()
    user = User(
        role_id=role.id,
        full_name=full_name,
        email=email,
        phone=phone,
        password_hash=hash_password(DEMO_PASSWORD),
        quartier_id=quartier.id if quartier else None,
        is_active=True,
    )
    db.session.add(user)
    db.session.flush()
    return user


def seed_demo_data():
    """Seed clearly labeled hackathon demo users, household, and placeholder service."""
    ndendere = Quartier.query.filter_by(nom="Ndendere").first()
    ibanda = Commune.query.filter_by(nom="Ibanda").first()

    _get_or_create_demo_user(
        "admin",
        "Demo Admin Kivu",
        "admin@kivu-demo.local",
        "DEMO-ADMIN-0001",
    )
    firefighter = _get_or_create_demo_user(
        "firefighter",
        "Demo Équipe Pompiers Ibanda",
        "pompier@kivu-demo.local",
        "DEMO-FIRE-0001",
        quartier=ndendere,
    )
    if firefighter and not FirefighterProfile.query.filter_by(user_id=firefighter.id).first():
        db.session.add(
            FirefighterProfile(
                user_id=firefighter.id,
                badge_number="DEMO-FF-01",
                station_name="Caserne Démo Ibanda",
                commune_id=ibanda.id if ibanda else None,
                availability_status="available",
            )
        )

    if ndendere:
        _get_or_create_demo_user(
            "neighborhood_chief",
            "Demo Chef de Quartier Ndendere",
            "chef.ndendere@kivu-demo.local",
            "DEMO-CHIEF-0001",
            quartier=ndendere,
        )
        head = _get_or_create_demo_user(
            "household_head",
            "Demo Chef de Ménage Ndendere",
            "menage.ndendere@kivu-demo.local",
            "DEMO-HOUSE-0001",
            quartier=ndendere,
        )
        if head and not Household.query.filter_by(code="DEMO-HH-ND-001").first():
            hh_nd = Household(
                head_user_id=head.id,
                quartier_id=ndendere.id,
                code="DEMO-HH-ND-001",
                address_label="Avenue Démo, Ndendere (données hackathon)",
                contact_phone="DEMO-HOUSE-0001",
                occupants_count=5,
                latitude=ndendere.latitude,
                longitude=ndendere.longitude,
                is_verified=True,
            )
            db.session.add(hh_nd)
            db.session.flush()
        else:
            hh_nd = Household.query.filter_by(code="DEMO-HH-ND-001").first()

        if hh_nd and not Sensor.query.filter_by(device_id="SENSOR-001").first():
            db.session.add(
                Sensor(
                    device_id="SENSOR-001",
                    household_id=hh_nd.id,
                    quartier_id=ndendere.id,
                    status="active",
                    smoke_threshold=600.0,
                    temp_threshold=55.0,
                    gas_threshold=500.0,
                    consecutive_required=2,
                )
            )

    panzi = Quartier.query.filter_by(nom="Panzi").first()
    if panzi:
        hh_pz = Household.query.filter_by(code="DEMO-HH-PZ-001").first()
        if hh_pz is None:
            hh_pz = Household(
                quartier_id=panzi.id,
                code="DEMO-HH-PZ-001",
                address_label="Avenue Démo, Panzi (données hackathon)",
                contact_phone="DEMO-HOUSE-0002",
                occupants_count=4,
                latitude=panzi.latitude,
                longitude=panzi.longitude,
                is_verified=True,
            )
            db.session.add(hh_pz)
            db.session.flush()
        if not Sensor.query.filter_by(device_id="SENSOR-002").first():
            db.session.add(
                Sensor(
                    device_id="SENSOR-002",
                    household_id=hh_pz.id,
                    quartier_id=panzi.id,
                    status="active",
                    smoke_threshold=600.0,
                    temp_threshold=55.0,
                    gas_threshold=500.0,
                    consecutive_required=2,
                )
            )

    _get_or_create_demo_user(
        "citizen",
        "Demo Citoyen Bukavu",
        "citoyen@kivu-demo.local",
        "DEMO-CITIZEN-0001",
        quartier=ndendere,
    )

    if EmergencyService.query.count() == 0:
        db.session.add(
            EmergencyService(
                name="Service Incendie Bukavu (À configurer par l'administrateur)",
                service_type="fire",
                phone="[NUMÉRO LOCAL VÉRIFIÉ À CONFIGURER]",
                is_active=True,
                display_order=1,
            )
        )

    db.session.commit()
    logger.info("Base and demo hackathon seed verified.")
