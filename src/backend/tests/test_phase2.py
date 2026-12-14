"""Phase 2 tests: database foundation, auth/RBAC, and legacy citizen API compatibility."""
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


def test_seed_geography_and_roles(client):
    quartiers_res = client.get("/api/quartiers")
    assert quartiers_res.status_code == 200
    quartiers = quartiers_res.get_json()
    assert len(quartiers) == 13
    assert {q["commune"] for q in quartiers} == {"Ibanda", "Kadutu", "Bagira"}

    roles_res = client.get("/api/auth/roles")
    assert roles_res.status_code == 200
    role_codes = {r["code"] for r in roles_res.get_json()}
    assert role_codes == {
        "admin",
        "firefighter",
        "neighborhood_chief",
        "household_head",
        "citizen",
    }

    services_res = client.get("/api/emergency-services")
    assert services_res.status_code == 200
    assert len(services_res.get_json()) >= 1


def test_citizen_registration_login_and_privilege_escalation_blocked(client):
    bad_reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Attaquant",
            "email": "hack@example.com",
            "password": "password123",
            "role": "admin",
        },
    )
    assert bad_reg.status_code == 403

    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Jean Citoyen",
            "email": "jean@example.com",
            "password": "password123",
        },
    )
    assert reg.status_code == 201
    data = reg.get_json()
    assert data["user"]["role"] == "citizen"
    assert "password_hash" not in data["user"]

    me_res = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"}
    )
    assert me_res.status_code == 200
    assert me_res.get_json()["user"]["email"] == "jean@example.com"


def test_rbac_admin_routes_enforce_roles(client):
    assert client.get("/api/admin/users").status_code == 401

    citizen_token = _login(client, "citoyen@kivu-demo.local")
    assert (
        client.get(
            "/api/admin/users", headers={"Authorization": f"Bearer {citizen_token}"}
        ).status_code
        == 403
    )

    admin_token = _login(client, "admin@kivu-demo.local")
    list_res = client.get(
        "/api/admin/users", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert list_res.status_code == 200
    assert len(list_res.get_json()) == 5

    quartiers = client.get("/api/quartiers").get_json()
    panzi_id = next(q["id"] for q in quartiers if q["nom"] == "Panzi")

    # Neighborhood chief must be assigned to a quartier
    no_q = client.post(
        "/api/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "full_name": "Chef Panzi",
            "email": "chef.panzi@kivu-demo.local",
            "password": "password123",
            "role": "neighborhood_chief",
        },
    )
    assert no_q.status_code == 400

    created = client.post(
        "/api/admin/users",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "full_name": "Chef Panzi",
            "email": "chef.panzi@kivu-demo.local",
            "password": "password123",
            "role": "neighborhood_chief",
            "quartier_id": panzi_id,
        },
    )
    assert created.status_code == 201
    assert created.get_json()["quartier"] == "Panzi"


def test_legacy_citizen_alert_lifecycle_preserved(client):
    quartiers = client.get("/api/quartiers").get_json()
    ndendere_id = next(q["id"] for q in quartiers if q["nom"] == "Ndendere")

    d1 = {"X-Appareil": "device-1111111111"}
    d2 = {"X-Appareil": "device-2222222222"}
    d3 = {"X-Appareil": "device-3333333333"}

    create_res = client.post(
        "/api/alertes",
        headers=d1,
        json={"quartier_id": ndendere_id, "gravite": "grave", "description": "Fumée dense"},
    )
    assert create_res.status_code == 201
    alerte = create_res.get_json()
    assert alerte["statut"] == "signale"
    assert alerte["mienne"] is True
    assert alerte["quartier"] == "Ndendere"
    assert alerte["commune"] == "Ibanda"

    # Author cannot confirm own alert
    assert client.post(f"/api/alertes/{alerte['id']}/confirmer", headers=d1).status_code == 403

    # Duplicate active alert in same neighborhood blocked
    dup = client.post(
        "/api/alertes",
        headers=d2,
        json={"quartier_id": ndendere_id, "gravite": "moyen"},
    )
    assert dup.status_code == 409
    assert dup.get_json()["cle"] == "alerte_existante"

    # Two confirmations validate alert
    c1 = client.post(f"/api/alertes/{alerte['id']}/confirmer", headers=d2)
    assert c1.status_code == 200
    assert c1.get_json()["statut"] == "signale"

    c2 = client.post(f"/api/alertes/{alerte['id']}/confirmer", headers=d3)
    assert c2.status_code == 200
    assert c2.get_json()["statut"] == "confirme"

    # Detail timeline works
    detail = client.get(f"/api/alertes/{alerte['id']}", headers=d1).get_json()
    assert [e["type"] for e in detail["evenements"]] == [
        "signale",
        "confirmation",
        "confirmation",
    ]

    # Two extinction votes close alert
    e1 = client.patch(f"/api/alertes/{alerte['id']}/eteint", headers=d2)
    assert e1.status_code == 200
    assert e1.get_json()["statut"] == "confirme"

    e2 = client.patch(f"/api/alertes/{alerte['id']}/eteint", headers=d3)
    assert e2.status_code == 200
    assert e2.get_json()["statut"] == "eteint"

    stats = client.get("/api/stats").get_json()
    assert stats["total"] == 1
    assert stats["en_cours"] == 0
