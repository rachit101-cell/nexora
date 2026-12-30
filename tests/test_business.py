import pytest

from backend import db, extensions

prefix = "/api/v1/business"


@pytest.fixture
def on(monkeypatch, e):
    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")


def test_switch(e, client, retail, monkeypatch):
    body = dict(run_id=retail, alias="retail")
    assert client.post(prefix + "/connections", json=body).status_code == 404
    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")
    from fastapi.testclient import TestClient

    from backend.main import create_app

    a = TestClient(create_app(e), headers=dict(client.headers))
    a.get("/api/v1/session")
    x = a.post(prefix + "/connections", json=body)
    assert x.status_code == 201, x.text
    assert x.json() == a.post(prefix + "/connections", json=body).json()
    token = extensions.issue(e, retail)
    assert (
        a.post(
            prefix + "/connections",
            headers={"authorization": "Bearer " + token},
            json=body,
        ).status_code
        == 403
    )
    a.get("/api/v1/session?role=viewer")
    assert a.post(prefix + "/connections", json=body).status_code == 403
    with db.tx(e) as d:
        assert (
            sum(ev["kind"] == "business.changed" for ev in db.replay(d, retail, 0)) == 1
        )

    with db.tx(e, True) as d:
        for r in [retail, db.create_run(d)["id"]]:
            cid = db.uid()
            d.sql(
                "insert into biz_connections(id,run_id,org,alias) values(?,?,?,?)",
                cid,
                r,
                db.ORG,
                "saas",
            )
            d.sql(
                "insert into biz_resources values(?,?,?,1,1)",
                cid,
                "workers",
                cid + ":workers",
            )
        assert len(d.rows("select * from biz_resources where external='workers'")) == 2


from backend import monitor
from backend.business import connection
from backend.business.connectors import Retail, SaaS
from backend.business.discovery import discover


def make(e, r, alias):
    with db.tx(e, True) as d:
        key = db.uid()
        d.sql(
            "insert into biz_connections(id,run_id,org,alias) values(?,?,?,?)",
            key,
            r,
            db.ORG,
            alias,
        )
        return connection(d, key)


def current(e, c):
    with db.tx(e) as d:
        return connection(d, c["id"])


def test_discovery(e, fleet, retail, monkeypatch):
    import threading

    from tests import sandbox

    out = monitor.tick(e, fleet, retail, True)
    c = make(e, retail, "retail")
    a = Retail(e, c)
    discover(e, c, a)
    assert a.snapshot()["source"] == out["demand"]["id"]
    with sandbox.serve(0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            c = make(e, retail, "saas")
            a = SaaS(e, c, server.server_port)
            discover(e, c, a)
            with db.tx(e) as d:
                old = d.rows("select id from biz_resources where cid=?", c["id"])
            discover(e, current(e, c), a)
            with db.tx(e, True) as d:
                assert old == d.rows(
                    "select id from biz_resources where cid=?", c["id"]
                )
                assert len(old) == 4
                d.sql(
                    "insert into biz_goals(id,cid,active) values('test',?,1)", c["id"]
                )
            cat = server.businesses["saas"].catalog
            cat["resources"].remove("workers")
            cat["edges"] = [edge for edge in cat["edges"] if "workers" not in edge]
            discover(e, current(e, c), a)
            with db.tx(e) as d:
                assert not d.one("select active from biz_goals where id='test'")[
                    "active"
                ]
                assert (
                    d.sql(
                        "select count(*) from biz_resources where available=0"
                    ).scalar()
                    == 1
                )
            assert current(e, c)["status"] == "incomplete"
        finally:
            server.shutdown()


from backend import gemini
from backend.business import POLICY, planner
from backend.business.connectors import Unavailable


def setup_goal(e, r, cls, target):
    c = make(e, r, cls.catalog["domain"])
    a = cls(e, c)
    g = dict(
        id=db.uid(),
        cid=c["id"],
        policy=POLICY,
        metric=a.catalog["goal"]["metric"],
        units=a.catalog["units"],
        direction="at_most",
        mode="adaptive",
        target=target,
        revision=1,
    )
    return a, c, g


def test_compiler(e, retail, monkeypatch):
    import copy

    for cls, state, target, q in [
        (Retail, dict(forecast=30, shelf=20, reserve=25), 2, 8),
        (SaaS, dict(arrival_rate=37, workers=2), 0, 2),
    ]:
        a, c, g = setup_goal(e, retail, cls, target)
        s = dict(revision=1, state=state, metrics={g["metric"]: a.metric(state)})
        old = copy.deepcopy(s)
        refs = ["x", "y"]
        p = planner.compile_plan(a, c, g, s, refs)
        assert s == old
        w = p["workflow"]
        assert planner.validate(a, c, g, s, refs, w) == dict(tool=a.tool, amount=q)
        for move in [
            dict(tool="purchase", amount=1),
            dict(tool=a.tool, amount=True),
            dict(tool=a.tool, amount=1.0),
            dict(tool=a.inverse, amount=1),
            dict(tool=a.tool, amount=q, other=1),
        ]:
            with pytest.raises((ValueError, Unavailable)):
                planner.validate(a, c, g, s, refs, dict(w, action=move))
        with pytest.raises((ValueError, Unavailable)):
            planner.validate(a, c, g, s, refs, dict(w, evidence=[]))
    monkeypatch.setattr(gemini, "status", lambda: dict(enabled=True))
    monkeypatch.setattr(gemini, "call", lambda *x: ({"text": "{}"}, "test"))
    assert "invalid" in planner.explain(e, c, p)
    for rate in [0, 19, 20, 61]:
        s["state"]["arrival_rate"] = rate
        s["metrics"][g["metric"]] = a.metric(s["state"])
        assert planner.compile_plan(a, c, g, s, refs)["workflow"] is None


def test_preview(on, client, e, retail):
    c = make(e, retail, "saas")
    a = SaaS(e, c)
    discover(e, c, a)
    b = dict(
        connection_id=c["id"],
        metric="backlog_growth",
        target=0,
        priority=1,
        direction="at_most",
    )
    assert client.post(prefix + "/goals", json=dict(b, target=True)).status_code == 422
    g = client.post(prefix + "/goals", json=b).json()
    path = prefix + "/goals/" + g["id"]
    assert g["active"] == 0
    s = a.snapshot()
    assert (
        client.post(path + "/preview", json=dict(expected_revision=1)).json()["plan"][
            "before"
        ]
        == 17
    )
    assert s == a.snapshot()
    assert (
        client.post(
            path + "/activate",
            json=dict(expected_revision=1, mode="adaptive", policy_version="fake"),
        ).status_code
        == 403
    )
    assert (
        client.post(
            path + "/activate",
            json=dict(expected_revision=1, mode="observe", policy_version=POLICY),
        ).status_code
        == 200
    )
    assert current(e, c)["grants"] == []


from backend.business import runtime


def activate(e, r, cls=SaaS, target=0, mode="adaptive", adapter=None):
    c = make(e, r, cls.catalog["domain"])
    a = adapter(e, c) if adapter else cls(e, c)
    discover(e, c, a)
    with db.tx(e, True) as d:
        d.sql(
            "update biz_connections set grants_json=? where id=?",
            db.dump([a.tool] if mode in ("fixed", "adaptive") else []),
            a.cid,
        )
        d.sql(
            "insert into biz_goals(id,cid,metric,units,target,priority,direction,active,mode,policy,actor,expires) values(?,?,?,?,?,1,'at_most',1,?,?,'operator',?)",
            db.uid(),
            a.cid,
            a.catalog["goal"]["metric"],
            a.catalog["units"],
            target,
            mode,
            POLICY,
            db.now() + 3600,
        )
    return a


def cycle(a, n=1):
    for _ in range(n):
        runtime.cycle(a.e, a.cid, a, True)


def flow(a):
    with db.tx(a.e) as d:
        return d.one(
            "select * from biz_flows where cid=? order by rowid desc limit 1", a.cid
        )


def test_both(on, e, retail, fleet):
    for _ in range(30):
        out = monitor.tick(e, fleet, retail, True)
        inv = out["inventory"]["metrics"]
        if out["demand"]["metrics"]["mae"] < 3 and any(
            3 <= q - x <= 12 for q, x in zip(inv["request"], inv["allocation"])
        ):
            break
    a = activate(e, retail, Retail, 2)
    b = activate(e, retail)
    for adapter in [a, b]:
        before = adapter.snapshot()
        cycle(adapter)
        assert not flow(adapter)
        cycle(adapter)
        f = flow(adapter)
        assert f["state"] == "verified", f
        with db.tx(e) as d:
            op = d.one("select * from biz_operations where fid=?", f["id"])
            assert (
                len(d.one("select * from biz_checks where op=?", op["id"])["evidence"])
                == 2
            )
            print(
                adapter.tool,
                before["metrics"],
                op["request"]["amount"],
                op["receipt"]["metrics"],
            )
            assert op["receipt"]["metrics"] != before["metrics"]
            assert not d.rows("select * from actions")
    assert b.snapshot()["state"]["workers"] == 4


def test_intervening(on, e, retail, monkeypatch):
    a = activate(e, retail)
    original = a.apply

    def change(*args):
        original(*args)
        with db.tx(e, True) as d:
            d.sql("update biz_state set revision=revision+1")

    monkeypatch.setattr(a, "apply", change)
    cycle(a, 2)
    assert flow(a)["state"] == "escalated"
    assert current(e, a.c)["status"] == "blocked"


def test_stop(on, e, retail, monkeypatch):
    a = activate(e, retail)
    original = a.apply

    def change(*args):
        original(*args)
        with db.tx(e, True) as d:
            d.sql("update biz_connections set paused=1")

    monkeypatch.setattr(a, "apply", change)
    cycle(a, 2)
    assert flow(a)["state"] == "escalated"
    with db.tx(e) as d:
        assert len(d.rows("select * from biz_operations")) == 1


def test_controls(on, e, retail):
    a = activate(e, retail)
    for rate in [18, 61]:
        with db.tx(e, True) as d:
            d.sql(
                "insert or replace into biz_state values(?,1,?)",
                a.cid,
                db.dump(dict(workers=2, arrival_rate=rate)),
            )
        cycle(a, 4)
        assert (flow(a) is None) == (rate == 18)
    with db.tx(e, True) as d:
        assert len(d.rows("select * from biz_flows")) == 1
        d.sql("update biz_connections set paused=1")
        d.sql(
            "update biz_state set data_json=?",
            db.dump(dict(workers=2, arrival_rate=37)),
        )
    cycle(a, 3)
    with db.tx(e) as d:
        assert len(d.rows("select * from biz_samples")) == 12
        assert not d.rows("select * from biz_operations")


def test_restart(on, e, retail):
    import subprocess
    import sys

    a = activate(e, retail)
    cycle(a)
    code = (
        """import os
from backend.business import runtime
from backend import db
runtime.reconcile=lambda *args: os._exit(17)
runtime.cycle(db.engine(),'%s',force=True)"""
        % a.cid
    )
    import os

    child = subprocess.run(
        [sys.executable, "-c", code],
        env=dict(os.environ, NEXORA_BUSINESS_V2="1"),
        check=False,
    )
    assert child.returncode == 17
    assert a.snapshot()["revision"] == 2
    with db.tx(e, True) as d:
        d.sql("update biz_connections set lease=0,due=0")
    runtime.poll(e)
    runtime.poll(e)
    assert flow(a)["state"] == "verified"
    with db.tx(e) as d:
        assert d.sql("select count(*) from biz_rewards").scalar() == 1
    assert a.snapshot()["revision"] == 2


from benchmarks.business_fixture import RetryLoad


def initial(a, arrivals=28):
    with db.tx(a.e, True) as d:
        d.sql(
            "insert or replace into biz_state values(?,1,?)",
            a.cid,
            db.dump(dict(workers=2, arrival_rate=arrivals)),
        )


def test_inverse(on, e, retail):
    a = activate(e, retail, adapter=RetryLoad)
    initial(a)
    before = a.snapshot()
    cycle(a, 2)
    assert flow(a)["state"] == "compensated"
    assert a.snapshot()["state"] == before["state"]
    with db.tx(e) as d:
        assert [
            x["passed"] for x in d.rows("select * from biz_checks order by rowid")
        ] == [0, 1]


def test_fence(on, e, retail, fleet, monkeypatch):
    from tests.test_agents import incident

    a = activate(e, retail)
    cycle(a)
    real = runtime.execute

    def tamper(e, a, c, g, p):
        p["workflow"]["action"]["amount"] = True
        real(e, a, c, g, p)

    monkeypatch.setattr(runtime, "execute", tamper)
    cycle(a)
    assert flow(a)["state"] == "denied" and a.snapshot()["revision"] == 1
    monkeypatch.setattr(runtime, "execute", real)
    with db.tx(e, True) as d:
        d.sql("update biz_connections set grants_json='[]'")
    cycle(a, 2)
    assert flow(a)["state"] == "denied" and a.snapshot()["revision"] == 1
    monitor.tick(e, fleet, retail, True)
    b = activate(e, retail, Retail)
    incident(e, fleet, retail)
    cycle(b, 2)
    assert not flow(b)


def test_stale(on, e, retail, monkeypatch):
    a = activate(e, retail)
    cycle(a)
    real = runtime.execute

    def changed(e, a, c, g, p):
        initial(a, 29)
        real(e, a, c, g, p)

    monkeypatch.setattr(runtime, "execute", changed)
    cycle(a)
    assert flow(a)["state"] == "denied" and a.snapshot()["revision"] == 1


def test_learning(on, e, retail, client):
    from backend.learning import business_history, business_result

    a = activate(e, retail, adapter=RetryLoad)
    initial(a)
    cycle(a, 2)
    first = flow(a)
    assert first["state"] == "compensated"
    with db.tx(e, True) as d:
        op = d.one("select * from biz_operations where inverse=0")
        business_result(d, a.c, op, False, [])
        key = first["plan"]["bucket"]
        assert business_history(d, key) == {"1": (0, 1)}
        assert not business_history(d, key.replace("retail-demo", "another-tenant"))
        assert not business_history(d, key.replace("saas", "retail"))
    for _ in range(3):
        cycle(a, 5)
    last = flow(a)
    print(
        "Cold and warm",
        [
            (f["plan"]["order"], [x.get("score") for x in f["plan"]["options"]])
            for f in (first, last)
        ],
    )
    assert first["plan"]["order"] == ["a1", "a2"]
    assert last["plan"]["order"] == ["a2", "a1"]
    assert last["state"] == "verified"
    data = client.get(
        prefix + "/learning", params=dict(run_id=retail, goal_id=last["gid"])
    ).json()
    assert len(data["results"]) == 4 and data["hypotheses"][0]["occurrences"] == 4
    assert client.get(prefix + "/workflows/" + last["id"]).json()["operations"][0][
        "passed"
    ]
    assert (
        client.get(
            prefix + "/learning", params=dict(run_id="wrong", goal_id=last["gid"])
        ).status_code
        == 404
    )


def test_fixture_http_mutation(on, e, retail, monkeypatch):
    import threading

    from tests import sandbox

    with sandbox.serve(0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            a = activate(
                e, retail, adapter=lambda engine, c: SaaS(engine, c, server.server_port)
            )
            cycle(a, 2)
            assert flow(a)["state"] == "verified"
            assert server.businesses["saas"].data["workers"] == 4
            assert len(server.businesses["saas"].receipts) == 1
            with db.tx(e) as d:
                assert (
                    d.sql(
                        "select count(*) from biz_samples where kind='verification'"
                    ).scalar()
                    == 2
                )
        finally:
            server.shutdown()


def test_revoked_after_compile(on, e, retail, monkeypatch):
    a = activate(e, retail)
    cycle(a)
    real = runtime.execute

    def swap(e, a, c, g, p):
        with db.tx(e, True) as d:
            d.sql(
                "update biz_connections set revision=revision+1,grants_json='[]',paused=1"
            )
        real(e, a, c, g, p)

    monkeypatch.setattr(runtime, "execute", swap)
    cycle(a)
    assert a.snapshot()["revision"] == 1
    with db.tx(e) as d:
        assert not d.rows("select * from biz_receipts")


def test_lost_receipt(on, e, retail, monkeypatch):
    a = activate(e, retail)
    monkeypatch.setattr(a, "read_receipt", lambda *_: None)
    cycle(a, 3)
    assert flow(a)["state"] == "escalated" and a.snapshot()["revision"] == 2
    with db.tx(e) as d:
        assert not d.rows("select * from biz_rewards")


def test_generation():
    from scripts.business_types import generate

    assert generate() == (db.ROOT / "frontend/businessTypes.ts").read_text()
