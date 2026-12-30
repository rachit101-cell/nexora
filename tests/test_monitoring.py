import pytest

from backend import db
from backend.monitor import tick
from enterprise_sandbox.controller import queue


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("forecast_bias", "quality"),
        ("malformed", "schema"),
        ("timeout", "timeout"),
        ("benign_shift", None),
        ("hidden", None),
    ],
)
def test_windows(e, fleet, retail, kind, expected):
    r = retail
    for _ in range(2):
        tick(e, fleet, r, True)
    with db.tx(e) as d:
        assert not d.rows("select * from incidents")
        queue(d, dict(id=r), "forecast_bias" if kind == "hidden" else kind, 16)
    for _ in range(10):
        out = tick(e, fleet, r, True, kind != "hidden")
    with db.tx(e) as d:
        incidents = d.rows("select * from incidents")
        assert [x["symptom"] for x in incidents] == ([expected] if expected else [])
        if expected:
            assert incidents[0]["evidence"]["affected"] == [
                "demand",
                "inventory",
                "recommend",
                "support",
            ]
        if kind == "benign_shift":
            assert d.rows(
                "select metrics_json from observations where model_id='demand' order by tick desc"
            )[0]["metrics"]["shift"]["warning"]
        if kind == "hidden":
            assert out["demand"]["metrics"]["mae"] is None
        if kind in ("timeout", "malformed"):
            assert out["inventory"]["metrics"]["error"] == "blocked"
        assert out["fraud"]["valid"]
        if kind != "timeout":
            assert kind not in db.dump(db.replay(d, r, 0))
