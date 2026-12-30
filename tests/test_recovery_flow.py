import subprocess
import sys

import pytest

from backend import agents, db, executor, monitor
from tests.test_agents import incident


@pytest.mark.parametrize(
    "kind,broken,missing",
    [
        ("forecast_bias", False, False),
        ("malformed", False, False),
        ("timeout", False, False),
        ("forecast_bias", True, False),
        ("forecast_bias", False, True),
    ],
)
def test_execute(e, fleet, retail, kind, broken, missing):
    id = incident(e, fleet, retail, kind)["id"]
    with db.tx(e) as d:
        fraud = d.one("select * from outputs where node='fraud'")
    a = agents.coordinate(e, fleet, id, True)
    assert a
    if kind == "forecast_bias" and not broken and not missing:
        child = subprocess.run(
            [
                sys.executable,
                "-c",
                f"import os;from backend import db,executor;assert executor.apply(db.engine(),'{id}');os._exit(17)",
            ]
        )
        assert child.returncode == 17
    else:
        assert executor.apply(e, id)
    for _ in range(4):
        executor.reconcile(e, fleet, id, True, broken, missing)
    with db.tx(e) as d:
        i, run, dec, action = executor.context(d, id)
        print(
            [
                (x["metrics"]["batch"], x["metrics"]["new"], x["status"])
                for x in d.rows("select * from verifications")
            ]
        )
        print(kind, id, a, i["state"], action["status"])
        assert d.one("select * from outputs where node='fraud'") == fraud
        assert len(d.rows("select * from outcomes")) == int(not missing)
        assert i["state"] == (
            "escalated" if broken or missing or kind == "timeout" else "resolved"
        )
        assert monitor.route(d, retail)["config"] == {}
        if broken:
            assert action["status"] == "restored"
            check = d.one("select * from verifications")["metrics"]
            assert check["gain"] > 0.2 and not check["new"]["capacity_ok"]
        if missing:
            assert run["status"] == "paused"
        if kind != "forecast_bias":
            checks = d.rows("select * from verifications")
            assert len([x for x in checks if not x["metrics"]["restore"]]) == 2
            if kind == "timeout":
                assert (
                    checks[1]["metrics"]["new"]["mae"] > checks[1]["metrics"]["limit"]
                )
                assert action["status"] == "restored" and all(
                    x["status"] == "pass" for x in checks[2:]
                )


def test_stop(e, fleet, retail):
    id = incident(e, fleet, retail)["id"]
    agents.coordinate(e, fleet, id, True)
    with db.tx(e) as d:
        d.sql("update runs set status='paused'")
    assert not executor.apply(e, id)
    with pytest.raises(ValueError):
        agents.target({}, "deploy")


def test_stop_cancels_authorization(e, fleet, retail, client):
    id = incident(e, fleet, retail)["id"]
    agents.coordinate(e, fleet, id, True)
    p = f"/api/v1/runs/{retail}/pause"
    for index in (1, 2):
        assert client.post(
            p,
            json=dict(paused=index == 1, expected_revision=index),
            headers={"Idempotency-Key": str(index)},
        ).is_success
    assert not executor.apply(e, id)
    with db.tx(e) as d:
        assert executor.context(d, id)[0]["state"] == "escalated"
        assert monitor.route(d, retail)["revision"] == 2
        assert not d.rows("select * from outcomes")


def test_expiry_never_wins(e, fleet, retail):
    from enterprise_sandbox.controller import queue

    with db.tx(e) as d:
        queue(d, dict(id=retail), "forecast_bias", 2)
    for _ in range(5):
        monitor.tick(e, fleet, retail, True)
        executor.advance(e, fleet, retail, True)
    with db.tx(e) as d:
        assert not d.one("select * from incidents where state='resolved'")
        assert not d.one("select * from outcomes where reward=1")
