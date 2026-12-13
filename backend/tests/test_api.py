import json
import os
import sqlite3
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import events, main, monitor  # noqa: E402
from app.events import relay  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import demo_passwords, seed  # noqa: E402
from app.store import DATA, engine  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def client():
    seed(reset=True)
    with TestClient(app) as c:
        yield c


def auth(c, who):
    r = c.post("/api/login", json={"username": who, "password": demo_passwords()[who]})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def offered(c, h):
    return next(s for s in c.get("/api/shifts", headers=h).json() if s["status"] == "offered")


def test_rules_block_overtime_and_missing_cert(client):
    rahul, annmary = auth(client, "rahul"), auth(client, "annmary")
    sid = offered(client, rahul)["id"]
    r = client.post(f"/api/shifts/{sid}/claim", headers=rahul)
    assert r.status_code == 422 and "Overtime" in r.json()["detail"]
    r = client.post(f"/api/shifts/{sid}/claim", headers=annmary)
    assert r.status_code == 422 and "Not trained" in r.json()["detail"]


def test_swap_needs_manager_then_moves_shift(client):
    bisni, boss = auth(client, "bisni"), auth(client, "meera")
    sid = offered(client, bisni)["id"]
    assert client.post(f"/api/shifts/{sid}/claim", headers=bisni).status_code == 200
    assert client.post(f"/api/shifts/{sid}/approve", headers=bisni).status_code == 403
    assert client.post(f"/api/shifts/{sid}/approve", headers=boss).status_code == 200
    moved = next(s for s in client.get("/api/shifts", headers=bisni).json() if s["id"] == sid)
    assert moved["employee"] == "Bisni" and moved["status"] == "scheduled"
    assert client.get("/api/notifications", headers=boss).json()[0]["topic"] == "shift.swapped"


def test_uncovered_alert_and_cover_ranking(client):
    boss = auth(client, "meera")
    alert = client.get("/api/alerts", headers=boss).json()[0]
    ranked = client.get(f"/api/shifts/{alert['shift_id']}/cover", headers=boss).json()
    assert not ranked[0]["problems"] and ranked[-1]["problems"]


def test_leave_balance_and_coverage_warning(client):
    sreeraj, bisni, boss = auth(client, "sreeraj"), auth(client, "bisni"), auth(client, "meera")
    day = offered(client, sreeraj)["start"][:10]
    for h in (sreeraj, bisni):
        assert client.post("/api/leave", json={"start": day, "end": day}, headers=h).status_code == 200
    view = client.get("/api/leave", headers=boss).json()
    assert "2 people off" in view["warnings"][0]
    first = next(r for r in view["requests"] if r["employee"] == "Sreeraj")
    assert client.post(f"/api/leave/{first['id']}/approve", headers=boss).status_code == 200
    assert client.get("/api/leave", headers=sreeraj).json()["balance"] == 11


def test_expense_two_stage_approval_and_access(client):
    sreeraj, bisni = auth(client, "sreeraj"), auth(client, "bisni")
    boss, pay = auth(client, "meera"), auth(client, "pranav")
    r = client.post("/api/expenses", headers=sreeraj, data={"amount": "250.50", "category": "meal"},
                    files={"receipt": ("r.png", PNG, "image/png")})
    assert r.status_code == 200
    eid = client.get("/api/expenses", headers=sreeraj).json()[0]["id"]
    assert client.get(f"/api/expenses/{eid}/receipt", headers=bisni).status_code == 404
    assert client.post(f"/api/expenses/{eid}/approve", headers=pay).status_code == 409
    assert client.post(f"/api/expenses/{eid}/approve", headers=boss).status_code == 200
    assert client.post(f"/api/expenses/{eid}/approve", headers=pay).status_code == 200
    xml = client.get("/api/payroll/export", headers=pay).text
    assert "<pay:Reimbursement>250.50</pay:Reimbursement>" in xml


def test_no_token_is_rejected(client):
    assert client.get("/api/shifts").status_code == 401


def test_everyone_has_a_unique_id_and_title(client):
    team = client.get("/api/team", headers=auth(client, "anjali")).json()
    assert len({p["code"] for p in team}) == len(team) and all(p["title"] for p in team)


def test_hr_sees_staff_but_not_expenses(client):
    hr, staff = auth(client, "anjali"), auth(client, "bisni")
    assert len(client.get("/api/team", headers=hr).json()) == 5
    assert client.get("/api/team", headers=staff).status_code == 403
    assert client.get("/api/expenses", headers=hr).status_code == 403
    assert client.post("/api/leave/1/approve", headers=hr).status_code == 403


def test_wrong_password_then_lockout(client):
    bad = {"username": "anjali", "password": "guess"}
    for _ in range(5):
        assert client.post("/api/login", json=bad).status_code == 401
    good = {"username": "anjali", "password": demo_passwords()["anjali"]}
    assert client.post("/api/login", json=good).status_code == 429


def test_server_limits_what_each_role_gets(client):
    bisni, pay, boss = auth(client, "bisni"), auth(client, "pranav"), auth(client, "meera")
    mine = client.get("/api/shifts", headers=bisni).json()
    assert len(mine) < len(client.get("/api/shifts", headers=boss).json())
    assert all(s["employee"] == "Bisni" or s["status"] in ("open", "offered") for s in mine)
    assert client.get("/api/shifts", headers=pay).status_code == 403
    assert client.get("/api/leave", headers=pay).status_code == 403


def stream_as(c, who, after):
    """Read the live stream for one person from a given event number."""
    r = c.get("/api/stream", headers={**auth(c, who), "Last-Event-ID": str(after)})
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


@pytest.mark.skipif(engine.dialect.name != "sqlite", reason="change capture is written for SQLite")
def test_change_made_outside_the_app_is_captured(client):
    before = events.latest()
    with sqlite3.connect(DATA / "shiftly.db") as db:  # straight into the database
        db.execute("update shifts set status='open', employee_id=null where status='offered'")
    relay()
    found = [e for _, e in events.since(before)]
    assert [(e["topic"], e["before"], e["after"]) for e in found] == [("cdc.shifts", "offered", "open")]


def test_live_updates_are_filtered_by_role(client, monkeypatch):
    monkeypatch.setattr(main, "STREAM_SECONDS", 0.5)
    before = events.latest()
    sreeraj = auth(client, "sreeraj")
    client.post("/api/expenses", headers=sreeraj, data={"amount": 100, "category": "meal"},
                files={"receipt": ("r.png", PNG)}).raise_for_status()
    claim = client.get("/api/expenses", headers=auth(client, "meera")).json()[0]["id"]
    client.post(f"/api/expenses/{claim}/approve", headers=auth(client, "meera")).raise_for_status()

    assert stream_as(client, "anjali", before) == []  # HR is told nothing about money
    assert any(m.get("text") == "A claim is waiting for you" for m in stream_as(client, "pranav", before))
    assert any("payroll" in m.get("text", "") for m in stream_as(client, "sreeraj", before))
    other = stream_as(client, "bisni", before)
    assert other and not any("text" in m for m in other)  # refresh only, no details


def test_stream_needs_sign_in(client):
    assert client.get("/api/stream").status_code == 401


def test_health_page_is_for_managers_and_raises_alerts(client):
    monitor.reset()
    assert client.get("/api/system", headers=auth(client, "sreeraj")).status_code == 403
    for _ in range(5):
        client.post("/api/login", json={"username": "nobody", "password": "wrong"})
    body = client.get("/api/system", headers=auth(client, "meera")).json()
    assert all(s["up"] for s in body["services"])
    assert any("failed sign-ins" in a["text"] for a in body["alerts"])


class BrokerDown:
    def send(self, *_):
        raise ConnectionError("broker is down")


def test_events_wait_in_the_outbox_while_the_stream_is_down(client, monkeypatch):
    sreeraj = auth(client, "sreeraj")
    monkeypatch.setitem(events.state, "mode", "kafka")
    monkeypatch.setattr(events, "_producer", BrokerDown())
    client.post("/api/expenses", headers=sreeraj, data={"amount": 100, "category": "meal"},
                files={"receipt": ("r.png", PNG)}).raise_for_status()  # the user is not affected
    with pytest.raises(ConnectionError):
        relay()
    assert events.backlog() > 0
    monkeypatch.setattr(events, "_producer", None)  # back again
    events.state["problem"] = ""
    relay()
    assert events.backlog() == 0


def test_profiles_show_work_details_and_keep_private_ones(client):
    rahul, anjali = auth(client, "rahul"), auth(client, "anjali")
    assert client.get("/api/people").status_code == 401
    everyone = {p["name"]: p["id"] for p in client.get("/api/people", headers=rahul).json()}
    assert len(everyone) == 8 and "Meera" in everyone

    mine = client.get(f"/api/people/{everyone['Rahul']}", headers=rahul).json()
    assert mine["code"] and mine["joined"] and mine["email"] == "rahul@veltora.example"
    assert mine["manager"]["name"] == "Meera" and "leave_balance" in mine

    other = client.get(f"/api/people/{everyone['Bisni']}", headers=rahul).json()
    assert other["title"] == "Sales Associate" and "leave_balance" not in other
    assert "password_hash" not in other and "username" not in other
    assert "leave_balance" in client.get(f"/api/people/{everyone['Bisni']}", headers=anjali).json()
    assert client.get("/api/people/9999", headers=rahul).status_code == 404
