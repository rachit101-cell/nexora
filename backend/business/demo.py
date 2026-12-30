"""A single local judge workspace. Rotate its run without erasing any evidence."""

from pydantic import BaseModel
from fastapi import Request

from backend import db
from . import connection, emit, enabled, latest_demo, require


class Reset(BaseModel, extra="forbid", strict=True):
    previous: str | None
    revision: int | None


def mount(api, mutate, change_status, pause):
    @api.post("/business/demo/reset", status_code=201)
    def reset(q: Request, body: Reset):
        def rotate(d):
            require(enabled(), 403, "Local business sandbox only")
            old = latest_demo(d)
            require(
                (body.previous, body.revision)
                == ((old["id"], old["revision"]) if old else (None, None)),
                409,
                "Another operator changed the judge demo. Refresh first.",
            )
            if old:
                r = old["id"]
                require(
                    not d.one(
                        "select b.id from biz_connections b where b.run_id=? and "
                        "(b.lease>? or exists(select 1 from biz_operations o where o.cid=b.id and o.status='pending'))",
                        r,
                        db.now(),
                    )
                    and not d.one(
                        "select id from incidents where run_id=? and closed_at is null and state not in ('awaiting_review','executing')",
                        r,
                    ),
                    409,
                    "The judge demo is finishing a check or repair. Wait for it to finish before resetting.",
                )
                change_status(
                    d, r, pause(paused=True, expected_revision=old["revision"])
                )
                d.sql(
                    "update biz_goals set active=0,revision=revision+1 where active=1 and cid in (select id from biz_connections where run_id=?)",
                    r,
                )
                d.sql(
                    "update biz_connections set paused=1,grants_json='[]',revision=revision+1 where run_id=?",
                    r,
                )
            require(
                d.sql("select count(*) from runs where status='live'").scalar() < 8,
                429,
                "Eight sessions are running. Pause an unused one first.",
            )
            new = db.create_run(d, namespace="judge-" + db.uid())
            for alias in ("retail", "saas"):
                cid = db.uid()
                d.sql(
                    "insert into biz_connections(id,run_id,org,alias,status) values(?,?,?,?,'discovering')",
                    cid,
                    new["id"],
                    db.ORG,
                    alias,
                )
                emit(d, connection(d, cid), "business.changed", "discovering")
            return new

        return mutate(q, body, rotate)
