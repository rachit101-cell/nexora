from typing import Literal

from fastapi import Request
from pydantic import Field

from backend import db

from . import POLICY, connection, emit, require
from .api import Revision, Strict
from .connectors import REGISTRY
from .planner import compile_plan


class Goal(Strict):
    connection_id: str
    metric: str
    direction: Literal["at_most"]
    target: int = Field(ge=0, le=10000)
    priority: int = Field(ge=1, le=10)


class Activate(Revision):
    mode: Literal["observe", "preview", "fixed", "adaptive"]
    policy_version: str


def load(d, gid):
    g = d.one("select * from biz_goals where id=?", gid)
    require(g, 404, "Unknown goal")
    return g, connection(d, g["cid"])


def mount(api, e, mutate):
    @api.post("/business/goals", status_code=201)
    def propose(q: Request, body: Goal):
        def add(d):
            c = connection(d, body.connection_id)
            cat = REGISTRY[c["alias"]].catalog
            require(c["status"] == "ready")
            require(body.metric == cat["goal"]["metric"], 422, "Unmapped metric")
            gid = db.uid()
            d.sql(
                "insert into biz_goals(id,cid,metric,units,target,priority,direction,policy) values(?,?,?,?,?,?,?,?)",
                gid,
                c["id"],
                body.metric,
                cat["units"],
                body.target,
                body.priority,
                body.direction,
                POLICY,
            )
            emit(d, c, "business.changed", "proposed")
            return load(d, gid)[0]

        return mutate(q, body, add)

    @api.post("/business/goals/{gid}/activate")
    def activate(gid: str, q: Request, body: Activate):
        def start(d):
            g, c = load(d, gid)
            require(body.policy_version == POLICY, 403, "Policy mismatch")
            require(
                g["revision"] == body.expected_revision
                and c["status"] == "ready"
                and c["run_status"] == "live"
                and not c["paused"]
                and not d.one(
                    "select id from biz_operations where cid=? and status='pending'",
                    c["id"],
                )
            )
            grants = (
                [REGISTRY[c["alias"]].tool]
                if body.mode in ("fixed", "adaptive")
                else []
            )
            d.sql(
                "update biz_connections set grants_json=?,revision=revision+1,due=0 where id=?",
                db.dump(grants),
                c["id"],
            )
            d.sql(
                "update biz_goals set active=0,revision=revision+1 where cid=? and active=1 and id<>?",
                c["id"],
                gid,
            )
            d.sql(
                "update biz_goals set active=1,revision=revision+1,mode=?,actor=?,expires=?,last_input=null,streak=0 where id=?",
                body.mode,
                q.state.principal,
                db.now() + 3600,
                gid,
            )
            emit(d, c, "business.changed", "activated")
            return load(d, gid)[0]

        return mutate(q, body, start)

    @api.post("/business/goals/{gid}/preview")
    def preview(gid: str, q: Request, body: Revision):
        def simulate(d):
            g, c = load(d, gid)
            require(
                c["status"] == "ready"
                and g["revision"] == body.expected_revision
                and (not g["expires"] or g["expires"] > db.now())
            )
            sample = d.one(
                "select * from biz_samples where cid=? order by rowid desc limit 1",
                c["id"],
            )
            require(sample, 409, "No sample")
            a = REGISTRY[c["alias"]](e, c)
            p = compile_plan(a, c, g, sample["reading"], [sample["id"]])
            wid = db.uid()
            d.sql(
                "insert into biz_flows values(?,?,?,?,?,?,?,?)",
                wid,
                c["id"],
                gid,
                "preview",
                p["reason"],
                db.dump(p),
                db.iso(),
                db.iso(),
            )
            emit(d, c, "workflow.proposed", "preview", wid, p["evidence"])
            return dict(id=wid, plan=p)

        return mutate(q, body, simulate)
