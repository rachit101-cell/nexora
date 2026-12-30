from backend import db
from backend.reports import evaluate
from benchmarks.run import isolated, prepare, summarize, trial
from enterprise_sandbox.fleet import execute, live


def test_paired(fleet):
    m = prepare(fleet, 42)
    for v in ["v1", "v2"]:
        rt = dict(version=v, revision=1)
        b = live(fleet, 42, 9)
        for n, x in execute(m, b, rt).items():
            assert x["metrics"] == execute(fleet, b, rt)[n]["metrics"]
    e = isolated(m)
    rows = [
        trial(e, m, 42, "observe", sc, 0)
        for sc in ["clean", "forecast_bias", "forecast_bias"]
    ]
    assert rows[1]["detection_ticks"] == rows[2]["detection_ticks"] == 1
    assert rows[1]["unfilled"] == rows[2]["unfilled"]
    s = summarize(rows)["observe"]
    assert (
        s["harmful"],
        s["tp"],
        s["controls"],
        s["rate"],
        s["recovery_ticks"]["mean"],
    ) == (2, 2, 1, 0, None)


def test_export(client, e, fleet, tmp_path, monkeypatch):
    from backend import reports
    from benchmarks import run

    for mod in (reports, run):
        monkeypatch.setattr(mod, "ROOT", tmp_path)
    p = "/api/v1/benchmarks"
    body = dict(seeds=[42], modes=["observe"])
    client.get("/api/v1/session?role=viewer")
    assert client.post(p, json=body).status_code == 403
    client.get("/api/v1/session")
    x = client.post(p, json=body).json()
    with db.tx(e) as d:
        item = d.one("select * from benchmarks")
    evaluate(e, fleet, item)
    path = p + "/" + x["id"]
    assert client.get(path).json()["summary"]["observe"]["n"] == 10
    assert len(client.get(path + "/rows").text.splitlines()) == 11
    with db.tx(e) as d:
        assert not d.rows("select * from runs")


def test_one_escalation_per_episode(fleet):
    e = isolated(fleet)
    row = trial(e, prepare(fleet, 101), 101, "fixed", "malformed", 0)
    assert row["tp"] == 1 and row["fp"] == 0 and row["success"] == 0
