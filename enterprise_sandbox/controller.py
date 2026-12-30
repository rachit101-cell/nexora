from backend import db
from enterprise_sandbox.fleet import execute


def queue(d, run, kind, ticks):
    r = run["id"]
    j = db.uid()
    d.sql("insert into jobs values(?,?,'simulation',?,0,'queued','{}')", j, r, j)
    d.sql("insert into simulator values(?,?,null,?,'demand')", j, kind, ticks)
    d.emit(r, "run.changed", job_id=j, status="queued")
    return dict(job_id=j, status="queued")


def activate(d, r, t):
    job = d.one(
        "select * from jobs where run_id=? and kind='simulation' and status='queued'", r
    )
    if job:
        j = job["id"]
        d.sql("update simulator set start=?,expiry=expiry+?-1 where job=?", t, t, j)
        d.sql("update jobs set status='done' where id=?", j)
        d.sql(
            "update routes set config_json=?,revision=revision+1 where run_id=? and model_id='demand'",
            db.dump(dict(handle=j)),
            r,
        )
        d.emit(r, "run.changed", status="route updated")


def infer(e, obj, b, route, t, virtual=False, branch=False, **kwargs):
    handle = route["config"].get("handle")
    effect = None
    if handle:
        with db.tx(e) as d:
            effect = d.sql(
                "select scenario from simulator where job=? and ? between start and expiry",
                handle,
                t,
            ).scalar()
    return execute(obj, b, route, effect, branch, virtual, **kwargs)
