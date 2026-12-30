import pytest

from backend import agents, db, monitor
from enterprise_sandbox.controller import queue


def incident(e, fleet, r, kind="forecast_bias"):
    with db.tx(e) as d:
        queue(d, dict(id=r), kind, 12)
    for _ in range(2):
        monitor.tick(e, fleet, r, True)
    with db.tx(e) as d:
        return d.one("select * from incidents where run_id=? order by rowid desc", r)


def test_plan(e, fleet, retail):
    i = incident(e, fleet, retail)
    with db.tx(e) as d:
        before = monitor.route(d, retail)
    a = agents.coordinate(e, fleet, i["id"], True, True)
    assert a and not agents.coordinate(e, fleet, i["id"], True)
    with db.tx(e) as d:
        assert monitor.route(d, retail) == before
        assert d.one("select * from decisions")["selected"] == "restore_checkpoint"
        assert len(d.rows("select * from actions")) == 1
        with pytest.raises(ValueError):
            agents.move(d, i, "investigating", "observer", "investigator")


def test_proposal():
    for data in [
        None,
        "bad",
        '{"ranked_ids":["delete"],"evidence_ids":["a"],"summary":"go","abstain":false}',
    ]:
        assert agents.proposal(data, [], [])[0] is None


def test_stale(e, fleet, retail):
    i = incident(e, fleet, retail)
    with db.tx(e) as d:
        d.sql("update runs set graph_revision=99")
    assert not agents.coordinate(e, fleet, i["id"])
    with db.tx(e) as d:
        assert d.one("select * from incidents")["state"] == "escalated"
