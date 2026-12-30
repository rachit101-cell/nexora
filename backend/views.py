from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field

from backend.db import BASE, G, tx
from enterprise_sandbox.controller import queue


class Fault(BaseModel, extra="forbid", strict=True):
    node: Literal["demand"]
    kind: Literal["forecast_bias", "timeout", "malformed", "benign_shift"]
    ticks: int = Field(ge=1, le=20)


def mount(api, e, mutate, getrun, page, fail):
    @api.post("/runs/{r}/faults", status_code=202)
    def faults(q: Request, r: str, body: Fault):
        def submit(d):
            run = getrun(d, r)
            if run["status"] != "live" or d.one(
                "select id from incidents where run_id=? and closed_at is null", r
            ):
                fail(409, "Run is paused or incident is open")
            if d.one("select id from jobs where run_id=? and status='queued'", r):
                fail(429, "Already queued")
            return queue(d, run, body.kind, body.ticks)

        return mutate(q, body, submit)

    @api.get("/runs/{r}/observations")
    def observations(r: str, model_id: str | None = None, cursor: int = 0):
        with tx(e) as d:
            getrun(d, r)
            return page(
                d.rows(
                    "select * from observations where run_id=? and (? is null or model_id=?) order by rowid desc limit 101 offset ?",
                    r,
                    model_id,
                    model_id,
                    cursor,
                ),
                cursor,
            )

    @api.get("/runs/{r}/models")
    def models(r: str, cursor: int = 0):
        with tx(e) as d:
            getrun(d, r)
            rows = d.rows(
                "select m.id,m.kind,m.capabilities_json,r.version,r.revision from models m join routes r on r.model_id=m.id where r.run_id=?",
                r,
            )
            for x in rows:
                x["versions"] = d.rows(
                    "select version,calibration_mae from versions where model_id=?",
                    x["id"],
                )
                x["latest"] = d.one(
                    "select * from observations where run_id=? and model_id=? order by tick desc limit 1",
                    r,
                    x["id"],
                )
            return page(rows[cursor:])

    @api.get("/runs/{r}/graph")
    def graph(r: str):
        with tx(e) as d:
            run = getrun(d, r)
            return dict(
                nodes=(G if run["graph_revision"] == 2 else BASE)["nodes"],
                graph_revision=run["graph_revision"],
                edges=d.rows(
                    "select * from edges where graph_revision=?", run["graph_revision"]
                ),
                lineage=d.rows(
                    "select id,model_id,parent_ids_json from observations where run_id=? and tick=?",
                    r,
                    run["last_tick"],
                ),
            )

    @api.get("/runs/{r}/incidents")
    def incidents(r: str, state: str | None = None, cursor: int = 0):
        with tx(e) as d:
            getrun(d, r)
            return page(
                d.rows(
                    "select * from incidents where run_id=? and (? is null or state=?) order by rowid desc limit 101 offset ?",
                    r,
                    state,
                    state,
                    cursor,
                ),
                cursor,
            )

    @api.get("/runs/{r}/policy")
    def policy(r: str):
        with tx(e) as d:
            return d.one(
                "select config_json from policies where version=?",
                getrun(d, r)["policy_version"],
            )["config"]

    @api.get("/runs/{r}/incidents/{i}")
    def detail(r: str, i: str):
        with tx(e) as d:
            getrun(d, r)
            incident = d.one(
                "select * from incidents where id=? and run_id=?", i, r
            ) or fail(404, "Unknown incident")
            actions = d.rows(
                "select a.* from actions a join decisions x on a.decision_id=x.id where x.incident_id=?",
                i,
            )
            checks = []
            approvals = []
            for a in actions:
                checks.extend(
                    d.rows("select * from verifications where action_id=?", a["id"])
                )
                approvals.extend(
                    d.rows("select * from approvals where action_ref=?", a["id"])
                )
            return dict(
                **incident,
                timeline=d.rows(
                    "select * from messages where incident_id=? order by rowid", i
                ),
                decisions=d.rows("select * from decisions where incident_id=?", i),
                actions=actions,
                checks=checks,
                approvals=approvals,
                observations=d.rows(
                    "select * from observations where run_id=? and tick=?",
                    r,
                    incident["tick"],
                ),
            )

    @api.post("/runs/{r}/approvals/{a}")
    def review(q: Request, r: str, a: str, body: Verdict):
        from backend import agents, db, executor

        def submit(d):
            run = getrun(d, r)
            item = d.one(
                "select p.*,x.incident_id from approvals p join actions a on a.id=p.action_ref join decisions x on x.id=a.decision_id join incidents i on i.id=x.incident_id where p.id=? and i.run_id=?",
                a,
                r,
            ) or fail(404, "Unknown review")
            i, run, dec, action = executor.context(d, item["incident_id"])
            if not (
                run["status"] == "live"
                and item["expires_at"] > db.now()
                and item["verdict"] == "pending"
                and i["state"] == "awaiting_review"
                and body.expected_revision == item["revision"] == i["revision"]
                and action["id"] == item["action_ref"]
            ):
                fail(409, "Expired or stale review")
            d.sql(
                "update approvals set reviewer='reviewer',verdict=? where id=?",
                body.verdict,
                a,
            )
            if body.verdict == "approve":
                agents.move(d, i, "authorizing", "coordinator", "governor", approval=a)
                agents.move(
                    d, i, "executing", "governor", "executor", action=action["id"]
                )
                d.sql("update actions set status='approved' where id=?", action["id"])
                d.sql(
                    "insert into jobs values(?,?,'repair',?,0,'queued',?)",
                    db.uid(),
                    r,
                    action["id"],
                    db.dump(dict(incident=i["id"], revision=i["revision"])),
                )
            else:
                executor.escalate(d, i, action, "Review denied")
            return dict(id=a, verdict=body.verdict)

        return mutate(q, body, submit, "reviewer")

    @api.get("/runs/{r}/memory")
    def history(r: str, bucket: str | None = None, cursor: int = 0):
        with tx(e) as d:
            run = getrun(d, r)
            prefix = run["namespace"] + "|" + run["mode"] + "|%"
            args = (prefix, bucket, bucket)
            condition = " where bucket like ? and (? is null or bucket=?)"
            return dict(
                **page(
                    d.rows(
                        "select * from outcomes"
                        + condition
                        + " order by rowid desc limit 101 offset ?",
                        *args,
                        cursor,
                    ),
                    cursor,
                ),
                stats=d.rows(
                    "select * from strategy_stats" + condition + " limit 100", *args
                ),
                patterns=d.rows(
                    "select * from patterns" + condition + " limit 100", *args
                ),
            )


class Verdict(BaseModel, extra="forbid"):
    verdict: Literal["approve", "reject"]
    expected_revision: int
