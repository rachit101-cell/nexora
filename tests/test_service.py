import pytest

from backend import db, worker


def test_service(e, client, monkeypatch):
    c = client
    p = "/api/v1/runs"
    body = dict(seed=42, mode="adaptive")
    a = c.post(p, json=body)
    assert a.status_code == 201, a.text
    r = a.json()["id"]
    assert c.post(p, json=body).json() == a.json()
    assert c.post(p, json=dict(body, seed=1)).status_code == 409
    worker.beat(e)
    assert c.get("/api/v1/ready").status_code == 200
    t = db.now()
    monkeypatch.setattr(db, "now", lambda: t + 20)
    assert c.get("/api/v1/ready").status_code == 503
    worker.beat(e)
    assert c.post(
        p + "/" + r + "/pause", json=dict(paused=True, expected_revision=1)
    ).is_success
    e.dispose()
    with db.tx(e) as d:
        assert [x["status"] for x in db.replay(d, r, 0)] == ["live", "paused"]
        assert len(db.replay(d, r, 1)) == 1
        assert worker.claim(d, "a", r, "tick")
        assert not worker.claim(d, "a", r, "tick")
    c.get("/api/v1/session?role=viewer")
    assert c.post(p, json=body).status_code == 403
    monkeypatch.setenv("APP_ENV", "hosted")
    from backend.main import create_app

    with pytest.raises(RuntimeError):
        create_app(e)
