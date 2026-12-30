import json
import traceback
from typing import Annotated, Literal

from fastapi import Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend import db

ROOT = db.ROOT / "benchmarks/results"


class Experiment(BaseModel, extra="forbid", strict=True):
    seeds: list[Annotated[int, Field(ge=0, le=2147483647)]] = Field(
        min_length=1, max_length=10
    )
    modes: list[Literal["observe", "fixed", "adaptive"]] = Field(
        min_length=1, max_length=3
    )


def report(x):
    if x["status"] == "complete":
        path = ROOT / x["artifact_ref"]
        x["summary"] = json.loads((path / "summary.json").read_text())
        x["export"] = "/api/v1/benchmarks/" + x["id"] + "/rows"
    return x


def mount(api, e, mutate, page, fail):
    def get(b):
        with db.tx(e) as d:
            return d.one(
                "select * from benchmarks where id=? and org_id=?", b, db.ORG
            ) or fail(404, "Unknown report")

    @api.post("/benchmarks", status_code=202)
    def start(q: Request, body: Experiment):
        def submit(d):
            if len(set(body.seeds)) != len(body.seeds) or len(set(body.modes)) != len(
                body.modes
            ):
                fail(422, "Duplicate inputs")
            if d.one("select id from benchmarks where status in ('queued','running')"):
                fail(429, "Experiment busy")
            id = db.uid()
            d.sql(
                "insert into benchmarks values(?,?,?,'queued',null)",
                id,
                db.ORG,
                db.dump(body.model_dump()),
            )
            return dict(id=id, status="queued")

        return mutate(q, body, submit)

    @api.get("/benchmarks")
    def all_reports(cursor: int = 0):
        with db.tx(e) as d:
            return page(
                [
                    report(x)
                    for x in d.rows(
                        "select * from benchmarks where org_id=? order by rowid desc limit 101 offset ?",
                        db.ORG,
                        cursor,
                    )
                ],
                cursor,
            )

    @api.get("/benchmarks/{b}")
    def detail(b: str):
        return report(get(b))

    @api.get("/benchmarks/{b}/rows")
    def rows(b: str):
        x = get(b)
        if x["status"] != "complete":
            fail(409, "Results not ready")
        return FileResponse(
            ROOT / x["artifact_ref"] / "trials.csv",
            media_type="text/csv",
            filename="trials.csv",
        )


def evaluate(e, obj, item):
    from benchmarks.run import run

    try:
        artifact = run(obj, **item["config"])
        status = "complete"
    except Exception:
        traceback.print_exc()
        artifact, status = None, "failed"
    with db.tx(e, True) as d:
        d.sql(
            "update benchmarks set status=?,artifact_ref=? where id=?",
            status,
            artifact,
            item["id"],
        )
        d.audit("evaluator", "benchmark", item["id"], status)


def poll(e, obj, pool):
    with db.tx(e, True) as d:
        item = d.one("select * from benchmarks where status='queued'")
        if item:
            d.sql("update benchmarks set status='running' where id=?", item["id"])
            pool.submit(evaluate, e, obj, item)
