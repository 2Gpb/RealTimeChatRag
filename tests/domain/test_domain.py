import os
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from src.core.database import connect_domain
from src.domain.seed import seed

TICKET = {
    "service_id": "search",
    "subject": "Поиск",
    "description": "Не найден report.csv",
}


def headers(user="alice", key=None):
    token = os.environ[f"{user.upper()}_TOKEN"]
    result = {"Authorization": f"Bearer {token}"}
    if key:
        result["Idempotency-Key"] = key
    return result


def stored_ids(key):
    with connect_domain() as db:
        rows = db.execute(
            "SELECT ticket_id FROM tickets WHERE idempotency_key = %s", (key,)
        ).fetchall()
    return [row["ticket_id"] for row in rows]


def test_health_and_auth(client):
    assert client.get("/health").status_code == 200
    assert client.get("/account").status_code == 401
    assert (
        client.get("/account", headers={"Authorization": "Bearer bad"}).status_code
        == 401
    )


@pytest.mark.parametrize(
    "user,plan,status",
    [("alice", "Team", "degraded"), ("boris", "Business", "operational")],
)
def test_account_and_region(client, user, plan, status):
    auth = headers(user)
    assert client.get("/account", headers=auth).json()["plan"] == plan
    assert (
        client.get("/services/upload/status", headers=auth).json()["status"] == status
    )
    assert client.get("/services/bad/status", headers=auth).status_code == 422


def test_access(client):
    assert client.get("/tickets/T100", headers=headers()).json()["user_id"] == "alice"
    for user, ticket in [("alice", "T101"), ("alice", "T200"), ("olga", "T200")]:
        response = client.get(f"/tickets/{ticket}", headers=headers(user))
        assert response.status_code == 404
        assert "PRIVATE-BOREALIS" not in response.text


def test_validation(client):
    assert client.post("/tickets", headers=headers(), json=TICKET).status_code == 422
    for extra in [{"tenant_id": "borealis"}, {"user_id": "boris"}, {"subject": " "}]:
        response = client.post(
            "/tickets", headers=headers(key="invalid"), json=TICKET | extra
        )
        assert response.status_code == 422
    assert not stored_ids("invalid")


def test_concurrent_retries_and_seed(client):
    auth = headers(key="parallel")

    def create(_):
        response = client.post("/tickets", headers=auth, json=TICKET)
        assert response.status_code == 200
        assert "idempotency_key" not in response.json()
        return response.json()["ticket_id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(create, range(4)))
    assert len(set(ids)) == 1
    seed()
    assert stored_ids("parallel") == [ids[0]]
    changed = client.post("/tickets", headers=auth, json=TICKET | {"subject": "Другое"})
    assert changed.status_code == 409
    other = client.post("/tickets", headers=headers("boris", "parallel"), json=TICKET)
    assert other.json()["ticket_id"] != ids[0]
    assert other.json()["tenant_id"] == "borealis"


def test_lost_response(client):
    auth = headers(key="lost")
    with pytest.raises(httpx.RemoteProtocolError):
        client.post("/tickets", headers=auth | {"X-Test-Disconnect": "1"}, json=TICKET)
    original = stored_ids("lost")
    assert len(original) == 1
    retry = client.post("/tickets", headers=auth, json=TICKET)
    assert retry.json()["ticket_id"] == original[0]
    assert stored_ids("lost") == original
