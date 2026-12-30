"""Local, explicitly authorized business sandbox."""

import os

from fastapi import HTTPException

from backend import db

POLICY = "sandbox-1"


def enabled():
    return (
        os.getenv("NEXORA_BUSINESS_V2", "0") in ("1", "true")
        and os.getenv("APP_ENV", "local") in ("local", "judge")
    )


def require(condition, code=409, message="Refresh business state"):
    if not condition:
        raise HTTPException(code, message)


def connection(d, cid):
    c = d.one(
        "select b.*,r.status as run_status,r.revision as run_revision,r.namespace from biz_connections b join runs r on r.id=b.run_id where b.id=? and b.org=? and r.org_id=b.org and (r.namespace='demo' or r.namespace glob 'judge-*')",
        cid,
        db.ORG,
    )
    require(c, 404, "Unknown connection")
    return c


def emit(d, c, kind, state, fid=None, evidence=None):
    d.emit(
        c["run_id"],
        kind,
        connection_id=c["id"],
        workflow_id=fid,
        state=state,
        evidence_ids=evidence or [],
    )
    d.audit("worker" if fid else "business", kind, fid or c["id"], state)


def latest_demo(d):
    return d.one(
        "select id,revision,status from runs where org_id=? and namespace glob 'judge-*' order by rowid desc limit 1",
        db.ORG,
    )
