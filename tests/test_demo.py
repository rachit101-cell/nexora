from backend import db
from backend.business import runtime

RESET = "/api/v1/business/demo/reset"


def test_rotate(monkeypatch, e, retail, fleet):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.monitor import tick

    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")
    client = TestClient(
        create_app(e), headers={"Origin": "http://localhost:3000", "X-Nexora": "1"}
    )

    def reset(key, previous=None, revision=None):
        return client.post(
            RESET,
            json=dict(previous=previous, revision=revision),
            headers={"Idempotency-Key": key},
        )

    client.get("/api/v1/session?role=viewer")
    assert reset("view").status_code == 403
    client.get("/api/v1/session")
    a = reset("first")
    assert a.status_code == 201, a.text
    assert reset("first").json() == a.json()
    assert reset("other").status_code == 409
    r = a.json()["id"]
    assert tick(e, fleet, r)
    runtime.poll(e, r)
    con = client.get("/api/v1/business", params={"run_id": r}).json()["connections"]
    assert {c["alias"] for c in con} == {"retail", "saas"}
    assert all(c["status"] == "ready" and c["grants"] == [] for c in con)
    with db.tx(e, True) as d:
        d.sql("update biz_connections set lease=? where run_id=?", db.now() + 60, r)
        ns = d.one("select namespace from runs where id=?", r)["namespace"]
        d.sql(
            "insert into strategy_stats values(?,?,?,?,?)",
            ns + "|adaptive|test",
            "test",
            1,
            1,
            db.iso(),
        )
    assert reset("busy", r, 1).status_code == 409
    with db.tx(e, True) as d:
        d.sql("update biz_connections set lease=0 where run_id=?", r)
    b = reset("second", r, 1)
    assert b.status_code == 201, b.text
    assert reset("double", r, 1).status_code == 409
    n = b.json()["id"]
    assert client.get(f"/api/v1/runs/{r}/memory").json()["stats"]
    assert not client.get(f"/api/v1/runs/{n}/memory").json()["stats"]
    assert (
        client.post(
            f"/api/v1/runs/{r}/pause",
            json={"paused": False, "expected_revision": 2},
            headers={"Idempotency-Key": "revive"},
        ).status_code
        == 409
    )
    with db.tx(e) as d:
        assert d.one("select status from runs where id=?", retail)["status"] == "live"
        assert d.one("select status from runs where id=?", r)["status"] == "paused"
        assert (
            d.one(
                "select count(*) n from runs where namespace glob 'judge-*' and status='live'"
            )["n"]
            == 1
        )
        assert d.one("select seed,last_tick from runs where id=?", n) == dict(
            seed=42, last_tick=0
        )
    compact = client.get("/api/v1/runs?compact=true").json()["items"]
    assert [x["id"] for x in compact] == [n, retail]
    assert len(client.get("/api/v1/runs").json()["items"]) == 3
