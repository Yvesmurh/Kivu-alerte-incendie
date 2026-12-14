"""End-to-end backend tests covering Phases 3-11: IoT ingestion, detection, notifications, interventions, chief, household, analytics, and privacy."""
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app  # noqa: E402
from config import TestConfig  # noqa: E402
from extensions import db  # noqa: E402
from seed import DEMO_PASSWORD  # noqa: E402


@pytest.fixture()
def client():
    app = create_app(TestConfig)
    with app.test_client() as test_client:
        yield test_client
    with app.app_context():
        db.session.remove()
        db.drop_all()


def _login(client, identifier, password=DEMO_PASSWORD):
    res = client.post("/api/auth/login", json={"identifier": identifier, "password": password})
    assert res.status_code == 200
    return res.get_json()["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_sensor_scenarios_and_consecutive_threshold_logic(client):
    admin_token = _login(client, "admin@kivu-demo.local")

    # 1. NORMAL scenario -> no alert
    normal = client.post(
        "/api/simulator/trigger",
        headers=_auth(admin_token),
        json={"device_id": "SENSOR-001", "scenario": "NORMAL", "steps": 1},
    )
    assert normal.status_code == 201
    n_data = normal.get_json()["latest"]
    assert n_data["evaluation"]["risk_level"] == "normal"
    assert n_data["evaluation"]["alert_id"] is None

    # 2. WARNING scenario -> warning risk, no critical incident
    warn = client.post(
        "/api/simulator/trigger",
        headers=_auth(admin_token),
        json={"device_id": "SENSOR-001", "scenario": "WARNING", "steps": 1},
    )
    assert warn.status_code == 201
    w_data = warn.get_json()["latest"]
    assert w_data["evaluation"]["risk_level"] == "warning"
    assert w_data["evaluation"]["alert_id"] is None

    # 3. Single DANGER reading -> under_verification (detected risk, NOT yet verified incident)
    first_danger = client.post(
        "/api/sensors/readings",
        json={"device_id": "SENSOR-001", "temperature": 75, "smoke_level": 850, "gas_level": 700},
    )
    assert first_danger.status_code == 201
    ev1 = first_danger.get_json()["evaluation"]
    assert ev1["risk_level"] == "danger"
    assert ev1["alert_status"] == "under_verification"
    assert ev1["is_verified_incident"] is False

    # 4. Second consecutive DANGER reading -> confirmed critical alert & verified incident
    second_danger = client.post(
        "/api/sensors/readings",
        json={"device_id": "SENSOR-001", "temperature": 78, "smoke_level": 890, "gas_level": 740},
    )
    assert second_danger.status_code == 201
    ev2 = second_danger.get_json()["evaluation"]
    assert ev2["alert_status"] == "confirmed"
    assert ev2["is_verified_incident"] is True
    assert ev2["alert_id"] == ev1["alert_id"]


def test_privacy_and_role_isolation(client):
    # Trigger confirmed sensor alert in Ndendere
    admin_token = _login(client, "admin@kivu-demo.local")
    client.post(
        "/api/simulator/trigger",
        headers=_auth(admin_token),
        json={"device_id": "SENSOR-001", "scenario": "DANGER", "steps": 2},
    )

    # Public citizen endpoints must NOT leak household address or phone
    public_alerts = client.get("/api/alerts").get_json()
    assert len(public_alerts) == 1
    assert "household" not in public_alerts[0]

    legacy_active = client.get("/api/alertes/actives").get_json()
    assert len(legacy_active) == 1
    assert "household" not in legacy_active[0]

    # Citizen cannot access households or interventions or analytics
    cit_token = _login(client, "citoyen@kivu-demo.local")
    assert client.get("/api/households", headers=_auth(cit_token)).status_code == 403
    assert client.get("/api/interventions", headers=_auth(cit_token)).status_code == 403
    assert client.get("/api/analytics/overview", headers=_auth(cit_token)).status_code == 403

    # Create a Panzi alert (citizen) and verify Ndendere chief does NOT see Panzi alerts
    quartiers = client.get("/api/quartiers").get_json()
    panzi_id = next(q["id"] for q in quartiers if q["nom"] == "Panzi")
    client.post(
        "/api/alertes",
        headers={"X-Appareil": "citizen-panzi-0001"},
        json={"quartier_id": panzi_id, "gravite": "moyen", "description": "Fumée à Panzi"},
    )

    chief_token = _login(client, "chef.ndendere@kivu-demo.local")
    chief_alerts = client.get("/api/chief/alerts", headers=_auth(chief_token)).get_json()
    assert len(chief_alerts) == 1
    assert chief_alerts[0]["quartier"] == "Ndendere"
    assert "household" in chief_alerts[0]
    assert chief_alerts[0]["household"]["contact_phone"] == "DEMO-HOUSE-0001"

    # Chief cannot resolve alerts or update firefighter interventions
    panzi_alert_id = next(a["id"] for a in public_alerts if a["quartier"] == "Panzi") if any(
        a["quartier"] == "Panzi" for a in public_alerts
    ) else client.get("/api/alerts").get_json()[0]["id"]
    assert (
        client.patch(
            f"/api/alerts/{panzi_alert_id}/status",
            headers=_auth(chief_token),
            json={"status": "resolved"},
        ).status_code
        == 403
    )


def test_full_hackathon_10_step_demonstration_workflow(client):
    admin_token = _login(client, "admin@kivu-demo.local")
    ff_token = _login(client, "pompier@kivu-demo.local")
    chief_token = _login(client, "chef.ndendere@kivu-demo.local")
    hh_token = _login(client, "menage.ndendere@kivu-demo.local")

    # Step 1-3: Simulated household sensor detects dangerous conditions -> backend receives -> alert generated
    sim_res = client.post(
        "/api/simulator/trigger",
        headers=_auth(admin_token),
        json={"device_id": "SENSOR-001", "scenario": "DANGER", "steps": 2},
    )
    assert sim_res.status_code == 201
    ev = sim_res.get_json()["latest"]["evaluation"]
    alert_id = ev["alert_id"]
    assert ev["alert_status"] == "confirmed"

    # Step 4: Firefighter dashboard receives active intervention + alert
    interventions = client.get(
        "/api/interventions?scope=active", headers=_auth(ff_token)
    ).get_json()
    assert len(interventions) == 1
    iv = interventions[0]
    assert iv["alert_id"] == alert_id
    assert iv["status"] == "new"
    assert iv["household"]["address_label"] == "Avenue Démo, Ndendere (données hackathon)"

    ff_notifs = client.get("/api/notifications", headers=_auth(ff_token)).get_json()
    assert any(n["alert_id"] == alert_id for n in ff_notifs)

    # Step 5: Household head receives notification & sees sensor alert
    hh_notifs = client.get("/api/notifications", headers=_auth(hh_token)).get_json()
    assert any(n["alert_id"] == alert_id for n in hh_notifs)
    hh_data = client.get("/api/households/me", headers=_auth(hh_token)).get_json()
    assert len(hh_data["sensors"]) == 1
    assert hh_data["sensors"][0]["latest_reading"]["risk_level"] == "danger"

    # Step 6: Neighborhood chief receives notification & sees neighborhood alert
    chief_notifs = client.get("/api/notifications", headers=_auth(chief_token)).get_json()
    assert any(n["alert_id"] == alert_id for n in chief_notifs)
    chief_alerts = client.get("/api/chief/alerts", headers=_auth(chief_token)).get_json()
    assert len(chief_alerts) == 1

    # Step 7: Firefighter accepts the intervention
    acc = client.post(
        f"/api/interventions/{iv['id']}/accept", headers=_auth(ff_token)
    )
    assert acc.status_code == 200
    assert acc.get_json()["status"] == "accepted"

    # Step 8: Neighborhood chief acknowledges notification & confirms community assistance organized
    ack = client.post(
        f"/api/chief/alerts/{alert_id}/acknowledge", headers=_auth(chief_token), json={}
    )
    assert ack.status_code == 200
    assert ack.get_json()["chief_acknowledged"] is True

    assist = client.post(
        f"/api/chief/alerts/{alert_id}/community-assistance",
        headers=_auth(chief_token),
        json={"notes": "Voisinage mobilisé avec seaux d'eau et périmètre dégagé"},
    )
    assert assist.status_code == 200
    assert assist.get_json()["community_assistance_organized"] is True

    # Step 9: Firefighter updates intervention status through on_the_way -> arrived -> resolved
    for st in ("on_the_way", "arrived"):
        upd = client.patch(
            f"/api/interventions/{iv['id']}/status",
            headers=_auth(ff_token),
            json={"status": st},
        )
        assert upd.status_code == 200
        assert upd.get_json()["status"] == st

    resolved = client.patch(
        f"/api/interventions/{iv['id']}/status",
        headers=_auth(ff_token),
        json={
            "status": "resolved",
            "report": "Feu maîtrisé par l'équipe d'intervention.",
            "cause_category": "electrical_fault",
            "damage_summary": "Dommages limités à la cuisine.",
            "casualties_reported": 0,
        },
    )
    assert resolved.status_code == 200
    assert resolved.get_json()["status"] == "resolved"
    assert resolved.get_json()["incident"]["cause_category"] == "electrical_fault"

    # Step 10: Incident is recorded in analytics dashboard
    analytics = client.get("/api/analytics/overview", headers=_auth(admin_token)).get_json()
    assert analytics["summary"]["total_reported"] == 1
    assert analytics["summary"]["confirmed_incidents"] == 1
    assert analytics["summary"]["false_alarms"] == 0
    assert analytics["summary"]["avg_response_time_minutes"] is not None
    assert analytics["by_cause"] == [{"cause": "electrical_fault", "total": 1}]
    assert any(
        n["quartier"] == "Ndendere" and n["confirmed"] == 1 and n["registered_households"] >= 1
        for n in analytics["by_neighborhood"]
    )


def test_household_manual_alert_firefighter_reject_and_admin_crud(client):
    admin_token = _login(client, "admin@kivu-demo.local")
    ff_token = _login(client, "pompier@kivu-demo.local")
    hh_token = _login(client, "menage.ndendere@kivu-demo.local")

    # Household head triggers manual alert
    hh_alert = client.post(
        "/api/households/me/alerts",
        headers=_auth(hh_token),
        json={"gravite": "grave", "description": "Départ de feu cuisine"},
    )
    assert hh_alert.status_code == 201
    alert_id = hh_alert.get_json()["id"]

    # Firefighter rejects then re-accepts
    ivs = client.get("/api/interventions?scope=active", headers=_auth(ff_token)).get_json()
    iv_id = ivs[0]["id"]
    rej = client.post(
        f"/api/interventions/{iv_id}/reject",
        headers=_auth(ff_token),
        json={"reason": "Camion en réparation, transfert équipe 2"},
    )
    assert rej.status_code == 200
    assert rej.get_json()["status"] == "rejected"

    acc = client.post(f"/api/interventions/{iv_id}/accept", headers=_auth(ff_token))
    assert acc.status_code == 200
    assert acc.get_json()["status"] == "accepted"

    # Admin registers new household & sensor & tests false_alarm filter in analytics
    quartiers = client.get("/api/quartiers").get_json()
    kasha_id = next(q["id"] for q in quartiers if q["nom"] == "Kasha")
    new_hh = client.post(
        "/api/households",
        headers=_auth(admin_token),
        json={
            "code": "DEMO-HH-KS-001",
            "quartier_id": kasha_id,
            "address_label": "Avenue Démo, Kasha",
            "contact_phone": "DEMO-HOUSE-0003",
            "occupants_count": 3,
        },
    )
    assert new_hh.status_code == 201

    new_sensor = client.post(
        "/api/sensors",
        headers=_auth(admin_token),
        json={"device_id": "SENSOR-003", "household_id": new_hh.get_json()["id"]},
    )
    assert new_sensor.status_code == 201

    # Mark alert as false alarm by admin and verify analytics filters
    fa = client.patch(
        f"/api/alerts/{alert_id}/status",
        headers=_auth(admin_token),
        json={"status": "false_alarm", "notes": "Fausse alerte test"},
    )
    assert fa.status_code == 200
    assert fa.get_json()["status"] == "false_alarm"

    filtered = client.get(
        "/api/analytics/overview?source=household&status=false_alarm",
        headers=_auth(admin_token),
    ).get_json()
    assert filtered["summary"]["total_reported"] == 1
    assert filtered["summary"]["false_alarms"] == 1


def test_frontend_static_assets_and_safety_guidance(client):
    for path in ("/", "/index.html", "/app.js", "/i18n.js", "/api.js", "/style.css"):
        res = client.get(path)
        assert res.status_code == 200, f"Failed static asset: {path}"

    guidance = client.get("/api/safety-guidance").get_json()
    assert "fr" in guidance and "sw" in guidance
    assert len(guidance["fr"]["prevention"]) >= 3
    assert len(guidance["sw"]["evacuation"]) >= 3

