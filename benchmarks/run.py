import argparse
import csv
import json
import statistics
import sys
import time

import numpy as np
import sklearn
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from backend import db, executor, monitor
from enterprise_sandbox import controller, fleet, seed

ROOT = db.ROOT / "benchmarks/results"
SCENARIOS = ["clean", "benign_shift", "forecast_bias", "malformed", "timeout"]
TRUTH = {"forecast_bias": "quality", "malformed": "schema", "timeout": "timeout"}


def isolated(obj):
    e = create_engine("sqlite://", poolclass=StaticPool)
    with db.tx(e) as d:
        d.c.connection.driver_connection.executescript(
            "pragma foreign_keys=on;"
            + (db.ROOT / "migrations/versions/schema.sql").read_text()
        )
        for n in db.G["nodes"]:
            name = n["id"]
            d.sql(
                "insert into models values(?,?,null,?,?,1,?)",
                name,
                db.ORG,
                n["kind"],
                n["active"],
                db.dump(db.P["allowed_actions"] if name == "demand" else []),
            )
            for v in n["versions"]:
                d.sql(
                    "insert into versions values(?,?,'in-memory',?,'{}')",
                    name,
                    v,
                    obj["meta"]["mae"][v] if name == "demand" else None,
                )
    return e


def prepare(obj, s, first_tick=1):
    batches = obj["days"][170:] + [
        fleet.live(obj, s, t) for t in range(first_tick, first_tick + 30)
    ]
    X = seed.features(obj["encoder"], np.vstack([b.x for b in batches]))
    predicted = {
        v: model.predict(X).reshape(-1, 32) for v, model in obj["models"].items()
    }
    scores = (
        obj["fraud"]
        .score_samples(np.vstack([b.transactions for b in batches]))
        .reshape(-1, 32)
    )
    return dict(
        obj,
        cache={
            b.ref: (
                {v: p[j].tolist() for v, p in predicted.items()},
                scores[j].tolist(),
            )
            for j, b in enumerate(batches)
        },
    )


def trial(e, obj, s, mode, scenario, repeat):
    start = time.perf_counter()
    stamp = db.iso()
    with db.tx(e) as d:
        r = db.create_run(d, s, mode, namespace="trial")["id"]
    deficit = missing = 0
    for t in range(1, 31):
        if t == 9 and scenario != "clean":
            with db.tx(e) as d:
                controller.queue(d, dict(id=r), scenario, 12)
        results = monitor.tick(e, obj, r, True)
        executor.advance(e, obj, r, True)
        if results is None:
            missing += 1
            continue
        inv = results["inventory"]["metrics"].get("unfilled")
        if inv is None:
            missing += 1
        else:
            deficit += inv
    with db.tx(e) as d:
        incidents = d.rows("select * from incidents where run_id=? order by tick", r)
        actions = d.rows(
            "select a.id,a.status,x.selected,x.candidates_json,x.incident_id from actions a join decisions x on x.id=a.decision_id join incidents i on i.id=x.incident_id where i.run_id=?",
            r,
        )
        truth = d.one(
            "select s.* from simulator s join jobs j on j.id=s.job where j.run_id=?", r
        )
        if truth:
            assert (
                truth["start"] == 9
                and truth["expiry"] == 20
                and truth["scenario"] == scenario
            )
    harmful = scenario in TRUTH
    match = next(
        (
            i
            for i in incidents
            if i["symptom"] == TRUTH.get(scenario)
            and 9 <= i["tick"] <= 20
            and i["node"] == "demand"
        ),
        None,
    )
    attempts = [a for a in actions if match and a["incident_id"] == match["id"]]
    success = bool(
        match
        and match["state"] == "resolved"
        and match["end_tick"] <= 20
        and any(a["status"] == "verified" for a in attempts)
    )
    return dict(
        seed=s,
        mode=mode,
        scenario=scenario,
        repeat=repeat,
        started=stamp,
        run=r,
        harmful=int(harmful),
        tp=int(bool(match)),
        fp=len(incidents) - int(bool(match)),
        fn=int(harmful and not match),
        success=int(success),
        detection_ticks=match["tick"] - 9 if match else None,
        recovery_ticks=match["end_tick"] - match["tick"] if success else None,
        elapsed_ms=round((time.perf_counter() - start) * 1000, 3),
        unfilled=deficit,
        blocked_ticks=missing,
        attempts=len(actions),
        first_success=int(bool(success and attempts[0]["status"] == "verified")),
        false_interventions=len(actions) if not harmful else 0,
        incident=match["id"] if match else None,
        evidence=db.dump(match["evidence"]["ids"]) if match else None,
        actions=db.dump(actions),
        terminal=match["state"] if match else None,
        alerts=db.dump(incidents),
    )


def summarize(rows):
    summary = {}
    for mode in sorted(set(x["mode"] for x in rows)):
        arm = [x for x in rows if x["mode"] == mode]

        def total(k):
            return sum(x[k] for x in arm)

        def ratio(a, b):
            return a / b if b else None

        tp, fp, fn = map(total, ["tp", "fp", "fn"])
        s = dict(
            n=len(arm),
            harmful=total("harmful"),
            tp=tp,
            fp=fp,
            fn=fn,
            precision=ratio(tp, tp + fp),
            recall=ratio(tp, tp + fn),
            recovered=total("success"),
            rate=ratio(total("success"), total("harmful")),
            unrecovered=total("harmful") - total("success"),
            first_success=total("first_success"),
            false_interventions=total("false_interventions"),
            controls=len(arm) - total("harmful"),
            unfilled_observed=total("unfilled"),
            blocked_ticks=total("blocked_ticks"),
            repeat_calls=sum(max(0, x["attempts"] - 1) for x in arm),
        )
        for k in ["detection_ticks", "recovery_ticks", "elapsed_ms"]:
            values = [x[k] for x in arm if x[k] is not None]
            s[k] = dict(
                n=len(values),
                mean=statistics.mean(values) if values else None,
                median=statistics.median(values) if values else None,
            )
        s["by_scenario"] = {
            name: dict(
                n=sum(x["scenario"] == name for x in arm),
                verified=sum(x["success"] for x in arm if x["scenario"] == name),
            )
            for name in SCENARIOS
        }
        summary[mode] = s
    return summary


def run(obj, seeds, modes, identifier=None):
    identifier = identifier or db.uid()
    out = ROOT / identifier
    out.mkdir(parents=True)
    print(out, flush=True)
    warm = isolated(obj)
    warmrows = [trial(warm, prepare(obj, 7), 7, "adaptive", sc, 0) for sc in TRUTH]
    with db.tx(warm) as d:
        stats = d.rows("select * from strategy_stats")
    warm.dispose()
    config = dict(
        commit=None,
        python=sys.version,
        sklearn=sklearn.__version__,
        model=obj["meta"],
        policy=db.P,
        seeds=seeds,
        modes=modes,
        start=db.iso(),
        warmup=warmrows,
        initial=stats,
        schedule="8 clean, 12 intervention, 10 follow-up, twice per seed/scenario/arm. Virtual deadline, batched cached inference.",
    )
    (out / "config.json").write_text(db.dump(config))
    rows = []
    with (out / "trials.csv").open("w", newline="") as file:
        for s in seeds:
            cached = prepare(obj, s)
            for scenario in SCENARIOS:
                for mode in modes:
                    e = isolated(obj)
                    if mode == "adaptive":
                        with db.tx(e) as d:
                            for x in stats:
                                d.sql(
                                    "insert into strategy_stats values(?,?,?,?,?)",
                                    *x.values(),
                                )
                    for repeat in range(2):
                        row = trial(e, cached, s, mode, scenario, repeat)
                        if not rows:
                            writer = csv.DictWriter(file, fieldnames=list(row))
                            writer.writeheader()
                        writer.writerow(row)
                        file.flush()
                        rows.append(row)
                    e.dispose()
            print("Completed", s, len(rows), flush=True)
    summary = summarize(rows)
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(db.dump(summary))
    return identifier


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", type=int, nargs="+", required=True)
    p.add_argument(
        "--modes", choices=["adaptive", "fixed", "observe"], nargs="+", required=True
    )
    args = p.parse_args()
    e = db.engine()
    identifier = run(seed.load(e), args.seeds, args.modes)
    with db.tx(e) as d:
        d.sql(
            "insert into benchmarks values(?,?,?,'complete',?)",
            identifier,
            db.ORG,
            db.dump(vars(args)),
            identifier,
        )
