from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field

from backend import db

from . import POLICY, connection, emit, require


class Strict(BaseModel, extra="forbid", strict=True):
    pass


class Connect(Strict):
    run_id: str
    alias: Literal["retail", "saas"]


class Revision(Strict):
    expected_revision: int = Field(ge=1)


class Pause(Revision):
    paused: bool


def mount(api, e, mutate, getrun, page):
    def info(d, c):
        return dict(
            **c,
            goals=d.rows(
                "select * from biz_goals where cid=? order by active desc,rowid desc limit 20",
                c["id"],
            ),
            pending=bool(
                d.one(
                    "select id from biz_operations where cid=? and status='pending'",
                    c["id"],
                )
            ),
        )

    @api.get("/business")
    def business(run_id: str):
        with db.tx(e) as d:
            getrun(d, run_id)
            return dict(
                policy=POLICY,
                connections=[
                    info(d, connection(d, x["id"]))
                    for x in d.rows(
                        "select id from biz_connections where run_id=? and org=?",
                        run_id,
                        db.ORG,
                    )
                ],
            )

    @api.post("/business/connections", status_code=201)
    def connect(q: Request, body: Connect):
        def add(d):
            run = getrun(d, body.run_id)
            require(run["namespace"] == "demo", 403, "Synthetic runs only")
            require(
                not d.one(
                    "select id from biz_connections where run_id=? and alias=?",
                    body.run_id,
                    body.alias,
                )
            )
            cid = db.uid()
            d.sql(
                "insert into biz_connections(id,run_id,org,alias) values(?,?,?,?)",
                cid,
                body.run_id,
                db.ORG,
                body.alias,
            )
            c = connection(d, cid)
            emit(d, c, "business.changed", "connected")
            return c

        return mutate(q, body, add)

    @api.post("/business/connections/{cid}/pause")
    def pause(cid: str, q: Request, body: Pause):
        def change(d):
            c = connection(d, cid)
            require(c["revision"] == body.expected_revision)
            require(
                body.paused or c["status"] != "blocked", 403, "Unresolved operation"
            )
            d.sql(
                "update biz_connections set paused=?,revision=revision+1 where id=?",
                body.paused,
                cid,
            )
            d.sql("update biz_goals set streak=0,last_input=null where cid=?", cid)
            emit(d, c, "business.changed", "paused" if body.paused else "resumed")
            return connection(d, cid)

        return mutate(q, body, change)

    @api.post("/business/connections/{cid}/discover", status_code=202)
    def discover(cid: str, q: Request, body: Revision):
        def queue(d):
            c = connection(d, cid)
            require(
                c["revision"] == body.expected_revision
                and c["status"] not in ("blocked", "discovering")
                and not d.one(
                    "select id from biz_operations where cid=? and status='pending'",
                    cid,
                )
            )
            require(c["run_status"] == "live", 409, "Resume the run before discovery")
            d.sql(
                "update biz_connections set status='discovering',revision=revision+1,grants_json='[]',due=0 where id=?",
                cid,
            )
            d.sql(
                "update biz_goals set active=0,streak=0,revision=revision+1 where cid=? and active=1",
                cid,
            )
            emit(d, c, "business.changed", "discovering")
            return dict(job_id=cid + "-" + str(c["revision"] + 1))

        return mutate(q, body, queue)

    @api.get("/business/connections/{cid}/graph")
    def graph(cid: str, revision: int | None = None):
        with db.tx(e) as d:
            c = connection(d, cid)
            return d.one(
                "select * from biz_graphs where cid=? and revision=?",
                cid,
                revision or c["graph_revision"],
            ) or dict(graph=None)

    @api.get("/business/connections/{cid}/snapshot")
    def snapshot(cid: str):
        with db.tx(e) as d:
            connection(d, cid)
            return dict(
                items=d.rows(
                    "select * from biz_samples where cid=? order by rowid desc limit 40",
                    cid,
                )
            )

    from . import goals

    goals.mount(api, e, mutate)

    @api.get("/business/workflows")
    def workflows(run_id: str, cursor: int = 0, connection_id: str | None = None):
        with db.tx(e) as d:
            getrun(d, run_id)
            return page(
                d.rows(
                    "select f.id,f.cid,f.gid,f.state,f.reason,f.created,f.updated from biz_flows f join biz_connections c on c.id=f.cid where c.run_id=? and c.org=? and (? is null or f.cid=?) order by f.rowid desc limit 101 offset ?",
                    run_id,
                    db.ORG,
                    connection_id,
                    connection_id,
                    cursor,
                ),
                cursor,
            )

    @api.get("/business/workflows/{fid}")
    def detail(fid: str):
        with db.tx(e) as d:
            f = d.one("select * from biz_flows where id=?", fid)
            require(f, 404, "Unknown workflow")
            c = connection(d, f["cid"])
            ops = d.rows(
                "select o.*,q.evidence_json,q.passed,q.reason as verdict,q.created as checked from biz_operations o left join biz_checks q on q.op=o.id where o.fid=? and o.cid=? order by o.rowid",
                fid,
                c["id"],
            )
            ids = f["plan"]["evidence"] + [
                ref for op in ops for ref in op["evidence"] or []
            ]
            evidence = [
                d.one("select * from biz_samples where id=? and cid=?", i, c["id"])
                for i in ids
            ]
            return dict(
                **f,
                operations=ops,
                evidence=evidence,
                timeline=d.rows(
                    "select seq,kind,created_at from events where run_id=? and json_extract(data_json,'$.workflow_id')=? order by seq",
                    c["run_id"],
                    fid,
                ),
            )

    @api.get("/business/learning")
    def results(run_id: str, goal_id: str):
        with db.tx(e) as d:
            g, c = goals.load(d, goal_id)
            require(c["run_id"] == run_id, 404, "Unknown goal")
            rows = d.rows(
                "select o.fid,r.*,o.request_json,q.evidence_json from biz_rewards r join biz_operations o on r.op=o.id join biz_checks q on q.op=o.id join biz_flows f on f.id=o.fid where f.gid=? and f.cid=? order by r.rowid desc limit 100",
                g["id"],
                c["id"],
            )
            patterns = d.rows(
                """select json_extract(plan_json,'$.bucket') as context,count(*) as occurrences,group_concat(created) as dates,group_concat(id) as ids
            from biz_flows where gid=? and cid=? and state!='preview' and julianday(created)>=julianday(?)-7 group by context having count(*)>=3""",
                g["id"],
                c["id"],
                db.iso(),
            )
            return dict(results=rows, hypotheses=patterns)

    @api.post("/business/connections/{cid}/revoke")
    def revoke(cid: str, q: Request, body: Revision):
        def stop(d):
            c = connection(d, cid)
            require(c["revision"] == body.expected_revision)
            d.sql(
                "update biz_connections set grants_json='[]',paused=1,revision=revision+1 where id=?",
                cid,
            )
            d.sql(
                "update biz_goals set active=0,revision=revision+1 where cid=? and active=1",
                cid,
            )
            emit(d, c, "business.changed", "revoked")
            return connection(d, cid)

        return mutate(q, body, stop)
