"""Paired synthetic business trials, never using an operational store or provider."""

import csv
import json
import os
import random
import statistics
import tempfile
import time
from pathlib import Path

from alembic import command
from alembic.config import Config

from backend import db
from backend.business import POLICY, connection, runtime
from backend.business.connectors import Retail, SaaS, Unavailable
from backend.business.discovery import discover
from benchmarks.business_fixture import RetryLoad


class SyntheticRetail(Retail):
    """A separate seeded test adapter. Live product uses the model observations."""

    def local(self, d, sku=None):
        row = d.one("select * from biz_state where cid=?", self.cid)
        state = row["data"]
        return dict(
            revision=row["revision"],
            state=state,
            metrics={"shortage": self.metric(state)},
        )

    def updated(self, d, snapshot, q):
        state = self.move(snapshot["state"].copy(), q)
        return dict(
            revision=snapshot["revision"] + 1,
            state=state,
            metrics={"shortage": self.metric(state)},
        ), state


def setup(e, seed, domain, mode, case):
    rng = random.Random(seed)
    if domain == "retail":
        cls = SyntheticRetail
        gap = {"clean": 1, "impossible": 18}.get(case, rng.randint(4, 11))
        state = dict(forecast=20 + gap, shelf=20, reserve=25)
    else:
        cls = RetryLoad if case == "retry_load" else SaaS
        rate = {"clean": 15, "impossible": 61, "retry_load": rng.randint(23, 29)}.get(
            case, rng.randint(31, 39)
        )
        state = dict(arrival_rate=rate, workers=2)
    with db.tx(e, True) as d:
        run = db.create_run(d, seed, mode)["id"]
        cid = db.uid()
        d.sql(
            "insert into biz_connections(id,run_id,org,alias) values(?,?,?,?)",
            cid,
            run,
            db.ORG,
            domain,
        )
        d.sql("insert into biz_state values(?,1,?)", cid, db.dump(state))
        c = connection(d, cid)
    a = cls(e, c)
    discover(e, c, a)
    goal = a.catalog["goal"]
    with db.tx(e, True) as d:
        d.sql(
            "update biz_connections set grants_json=? where id=?",
            db.dump([] if mode == "observe" else [a.tool]),
            cid,
        )
        d.sql(
            "insert into biz_goals(id,cid,metric,units,target,priority,direction,active,mode,policy,actor,expires) values(?,?,?,?,?,1,'at_most',1,?,?,'operator',?)",
            db.uid(),
            cid,
            goal["metric"],
            a.catalog["units"],
            goal["target"],
            mode,
            POLICY,
            db.now() + 3600,
        )
    return a


def trial(a, seed, domain, mode, case, index):
    e, cid = a.e, a.cid
    with db.tx(e) as d:
        offset = d.sql("select count(*) from biz_flows where cid=?", cid).scalar()
    # Each exposure has distinct arrivals in the same demand band. Set only
    # exogenous demand. Never reset worker counts, receipts or learned state.
    if case=="retry_load" and index:
        with db.tx(e,True) as d:
            data=d.one("select data_json from biz_state where cid=?",cid)["data"]
            data["arrival_rate"]=21+(random.Random(seed).randint(23,29)-21+index)%9
            d.sql("update biz_state set revision=revision+1,data_json=? where cid=?",db.dump(data),cid)
    before = a.snapshot()
    target = a.catalog["goal"]["target"]
    metric = a.catalog["goal"]["metric"]
    gap = before["metrics"][metric] - target
    feasible = gap > 0 and any(
        a.metric(a.move(before["state"].copy(), q)) <= target
        for q in range(1, a.limit + 1)
    )
    if case == "stale":
        original = a.snapshot
        counter = iter(range(10))

        def changed():
            if next(counter) == 2:
                with db.tx(e, True) as d:
                    d.sql("update biz_state set revision=revision+1 where cid=?", cid)
            return original()

        a.snapshot = changed
    if case == "lost_receipt":

        def unavailable(key):
            raise Unavailable("Injected outage")

        a.read_receipt = unavailable
    start = time.perf_counter()
    for _ in range(5 if index else 2):
        runtime.cycle(e, cid, a, True)
    elapsed = (time.perf_counter() - start) * 1000
    with db.tx(e) as d:
        flow = d.one(
            "select * from biz_flows where cid=? order by rowid limit 1 offset ?",
            cid,
            offset,
        )
        ops = (
            d.rows(
                "select * from biz_operations where fid=? order by rowid", flow["id"]
            )
            if flow
            else []
        )
        checks = (
            d.rows(
                "select q.* from biz_checks q join biz_operations o on o.id=q.op where o.fid=?",
                flow["id"],
            )
            if flow
            else []
        )
        observed = d.one(
            "select * from biz_samples where cid=? order by rowid desc limit 1", cid
        )
        status = flow["state"] if flow else ("healthy" if gap <= 0 else "unresolved")
        plan = flow["plan"] if flow else {}
        reason = (
            flow["reason"] if flow else ("Within target" if gap <= 0 else "No decision")
        )
        mutations = [
            d.one("select op from biz_receipts where op=? and cid=?", x["id"], cid)
            is not None
            for x in ops
        ]
    return dict(
        trial_id=f"{seed}-{domain}-{case}-{mode}-{index}",
        seed=seed,
        domain=domain,
        mode=mode,
        case=case,
        part="training" if case == "retry_load" and index < 3 else "evaluation",
        start_state=db.dump(before),
        target=target,
        policy=POLICY,
        planned=db.dump(plan.get("workflow")),
        options=db.dump(plan.get("options")),
        observed=db.dump(observed) if status != "escalated" else "unknown",
        status=status,
        evidence=db.dump(checks),
        mutations=sum(ok and not op["inverse"] for ok, op in zip(mutations, ops)),
        reversals=sum(ok and op["inverse"] for ok, op in zip(mutations, ops)),
        elapsed_ms=round(elapsed, 2),
        reason=reason,
        feasible=int(feasible),
        healthy=int(gap <= 0),
    )


def summary(rows):
    outcomes = [x for x in rows if x["feasible"]]
    clean = [x for x in rows if x["healthy"]]
    times = [x["elapsed_ms"] for x in outcomes if x["status"] == "verified"]
    return dict(
        trials=len(rows),
        feasible=len(outcomes),
        verified=len(times),
        correction_rate=len(times) / len(outcomes) if outcomes else None,
        controls=len(clean),
        false_interventions=sum(x["mutations"] for x in clean),
        unresolved=sum(x["status"] in ("escalated", "unresolved") for x in rows),
        compensated=sum(x["status"] == "compensated" for x in rows),
        mean_changes=statistics.mean(x["mutations"] + x["reversals"] for x in rows),
        median_verified_ms=statistics.median(times) if times else None,
    )


def main():
    os.environ.update(PLANNER_MODE="rules", NEXORA_BUSINESS_V2="1", APP_ENV="local")
    rows = []
    modes = ["observe", "fixed", "adaptive"]
    for mode in modes:
        with tempfile.TemporaryDirectory() as folder:
            os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(folder) / "trials.db")
            command.upgrade(Config("alembic.ini"), "head")
            e = db.engine()
            try:
                for seed in (101, 102):
                    for domain in ("retail", "saas"):
                        for case in [
                            "clean",
                            "feasible",
                            "impossible",
                            "stale",
                            "lost_receipt",
                        ] + (["retry_load"] if domain == "saas" else []):
                            a = setup(e, seed, domain, mode, case)
                            for j in range(4 if case == "retry_load" else 1):
                                rows.append(trial(a, seed, domain, mode, case, j))
            finally:
                if hasattr(e, "biz_http"):
                    server = e.biz_http[0]
                    server.shutdown()
                    server.server_close()
                e.dispose()
    output = db.ROOT / "docs/evidence/v2"
    output.mkdir(parents=True, exist_ok=True)
    with (output / "trials.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = {
        part: {
            m: summary([r for r in rows if r["mode"] == m and r["part"] == part])
            for m in modes
        }
        for part in ("training", "evaluation")
    }
    result["provenance"] = (
        "Seeds 101 and 102. New database per arm, fresh session per workload. Synthetic retail and private SaaS HTTP. Three retry-load exposures precede a held-out fourth occurrence per seed. Timing includes simulation and local coordinator ticks without sleeping."
    )
    with (output / "trials.csv").open() as f:
        raw = list(csv.DictReader(f))
    assert (
        sum(
            x["mode"] == "adaptive"
            and x["status"] == "verified"
            and x["part"] == "evaluation"
            for x in raw
        )
        == result["evaluation"]["adaptive"]["verified"]
    )
    for i in range(len(raw) // 3):
        group=[raw[i+j*len(raw)//3] for j in range(3)]
        assert len({db.dump(json.loads(r["start_state"])["state"]) for r in group})==1
        assert len({(r["seed"],r["case"],r["domain"],r["target"],r["policy"]) for r in group})==1
        # Revisions count genuine writes including reversals and will differ by arm.
        for r in group:
            earlier=[x for x in raw if x["seed"]==r["seed"] and x["case"]==r["case"] and x["domain"]==r["domain"] and x["mode"]==r["mode"] and x["trial_id"]<r["trial_id"]]
            assert json.loads(r["start_state"])["revision"]==1+sum(1+int(x["mutations"])+int(x["reversals"]) for x in earlier)
    (output / "summary.json").write_text(json.dumps(result, indent=2))
    print(result["evaluation"])


if __name__ == "__main__":
    main()
