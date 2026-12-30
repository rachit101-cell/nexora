import numpy as np
import pytest

from backend import db
from enterprise_sandbox.fleet import execute, live
from enterprise_sandbox.seed import SPLITS, graph, seed


def test_seed(e, tmp_path, fleet):
    m = seed(e, 42, tmp_path)
    n = seed(e, 42, tmp_path)
    assert np.array_equal(m["days"][0].x, n["days"][0].x)
    assert [i for a, b in SPLITS.values() for i in range(a, b)] == list(range(240))
    route = dict(version="v1", revision=3)
    out = execute(m, live(m, 42, 1), route)
    assert (
        out["demand"]["metrics"]["forecast"]
        == execute(fleet, live(fleet, 42, 1), route)["demand"]["metrics"]["forecast"]
    )
    assert out["inventory"]["metrics"]["units"] <= 1200
    assert out["recommend"]["metrics"]["inventory_revision"] == 3
    assert out["recommend"]["parents"] == [out["inventory"]["id"]]
    assert out["fraud"]["parents"] == []
    with db.tx(e) as d:
        r = db.create_run(d)["id"]
    e.dispose()
    with db.tx(e) as d:
        assert len(d.rows("select * from routes where run_id=?", r)) == 6
    print(db.dump(out))


@pytest.mark.parametrize(
    "change",
    [
        dict(edges=[["demand", "unknown"]]),
        dict(edges=db.G["edges"] + [["inventory", "demand"]]),
        dict(nodes=db.G["nodes"] * 2),
        dict(nodes=[dict(n, active="v9") for n in db.G["nodes"]]),
    ],
)
def test_bad_manifest(change):
    with pytest.raises(ValueError):
        graph(dict(db.G, **change))


def test_reservations_independent_of_projection(fleet):
    b = live(fleet, 42, 1)
    rt = dict(version="v1", revision=1)
    healthy = execute(fleet, b, rt)
    faulty = execute(fleet, b, rt, "forecast_bias")
    assert (
        healthy["inventory"]["metrics"]["reservations"]
        == faulty["inventory"]["metrics"]["reservations"]
    )
    assert len(healthy["recommend"]["metrics"]["products"]) > len(
        faulty["recommend"]["metrics"]["products"]
    )
    assert healthy["fraud"]["metrics"] == faulty["fraud"]["metrics"]
