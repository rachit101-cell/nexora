import networkx as nx
import numpy as np
from scipy.stats import ks_2samp

from backend import db
from backend.db import P, dump, iso, tx, uid
from enterprise_sandbox import controller
from enterprise_sandbox.fleet import live
from enterprise_sandbox.seed import graph


def detect(rows, baseline):
    current = rows[0]
    if current["metrics"].get("error") == "schema":
        return "schema"
    if len(rows) < 2:
        return None
    if all(
        x["metrics"].get("error") == "timeout"
        or x["latency_ms"] > P["latency_limit_ms"]
        for x in rows[:2]
    ):
        return "timeout"
    if all(
        (x["metrics"].get("mae") or 0) > max(P["mae_floor"], P["mae_ratio"] * baseline)
        for x in rows[: P["bad_windows"]]
    ):
        return "quality"


def shift(rows, obj):
    if len(rows) < 8 or rows[0]["tick"] % 4:
        return
    ref = np.concatenate([b.diagnostic for b in obj["days"][140:170]])
    values = []
    for k in (0, 4):
        sample = [
            v for x in rows[k : k + 4] for v in x["metrics"].get("diagnostic", [])
        ]
        if len(sample) < 128:
            return
        values.append(float(ks_2samp(sample, ref).statistic))
    return dict(
        feature="diagnostic",
        D=values,
        n=128,
        reference=len(ref),
        warning=min(values) > 0.2,
    )


def impact(node, obs):
    dag = graph()
    lookup = {x["model_id"]: x for x in obs}
    seen = [node]
    for a in nx.topological_sort(dag):
        if a in seen:
            for b in dag.successors(a):
                if (
                    b in lookup
                    and lookup[a]["id"] in lookup[b]["parent_ids"]
                    and lookup[a]["observed_at"] <= lookup[b]["observed_at"]
                ):
                    seen.append(b)
    return seen


def route(d, r):
    return d.one("select * from routes where run_id=? and model_id='demand'", r)


def observe(d, run, obj, t):
    r = run["id"]
    rows = d.rows(
        "select * from observations where run_id=? and model_id='demand' order by tick desc limit 8",
        r,
    )
    current = rows[0]
    baseline = obj["meta"]["mae"][current["version"]]
    drift = shift(rows, obj)
    if drift:
        current["metrics"]["shift"] = drift
        d.sql(
            "update observations set metrics_json=? where id=?",
            dump(current["metrics"]),
            current["id"],
        )
    symptom = detect(
        [x for x in rows if x["revision"] == current["revision"]], baseline
    )
    if not symptom:
        return
    last = d.one(
        "select * from incidents where run_id=? and node='demand' order by rowid desc limit 1",
        r,
    )
    if last and (
        not last["closed_at"]
        or (t - last["end_tick"] <= P["cooldown_ticks"] and symptom != "schema")
    ):
        return
    # A terminal escalation is still the same episode until the signal clears.
    if (
        last
        and last["state"] == "escalated"
        and last["symptom"] == symptom
        and last["evidence"]["route_revision"] == current["revision"]
    ):
        prior = d.rows(
            "select metrics_json,latency_ms from observations where run_id=? and model_id='demand' and tick>? and tick<?",
            r,
            last["end_tick"],
            t,
        )
        if all(detect([x, x], baseline) == symptom for x in prior):
            return
    obs = d.rows("select * from observations where run_id=? and tick=?", r, t)
    i = uid()
    evidence = dict(
        ids=[x["id"] for x in obs] + [x["id"] for x in rows[1:2]],
        affected=impact("demand", obs),
        baseline=baseline,
        graph_revision=run["graph_revision"],
        route_revision=current["revision"],
    )
    d.sql(
        "insert into incidents values(?,?,'demand',?,'detected',1,?,null,?,?,null)",
        i,
        r,
        symptom,
        iso(),
        dump(evidence),
        t,
    )
    d.emit(r, "incident.changed", i, state="detected", evidence_ids=evidence["ids"])


def tick(e, obj, r, virtual=False, labels=True):
    with tx(e, True) as d:
        run = d.one("select * from runs where id=? and status='live'", r)
        if not run:
            return
        t = run["last_tick"] + 1
        controller.activate(d, r, t)
        current = route(d, r)
    b = live(obj, run["seed"], t)
    if not labels:
        b.y = None
    out = controller.infer(e, obj, b, current, t, virtual)
    if run["graph_revision"] == 1:
        out = {k: v for k, v in out.items() if k not in ("churn", "support")}
    with tx(e, True) as d:
        if (
            route(d, r) != current
            or not d.sql(
                "update runs set last_tick=?,next_tick=? where id=? and last_tick=? and revision=? and status='live'",
                t,
                db.now() + P["tick_seconds"],
                r,
                t - 1,
                run["revision"],
            ).rowcount
        ):
            return
        for node, x in out.items():
            d.sql(
                "insert into observations values(?,?,?,?,?,?,?,?,?,?,?)",
                x["id"],
                r,
                t,
                node,
                x["version"],
                x["latency_ms"],
                x["valid"],
                dump(x["metrics"]),
                dump(x["parents"]),
                iso(),
                current["revision"] if node not in ("fraud", "churn") else 1,
            )
            if x["valid"]:
                d.sql("insert or replace into outputs values(?,?,?)", r, node, x["id"])
        d.emit(
            r, "observation.saved", tick=t, evidence_ids=[x["id"] for x in out.values()]
        )
        observe(d, run, obj, t)
    return out
