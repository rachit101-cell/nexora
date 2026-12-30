"""Single worker coordinator. Network calls always happen outside transactions."""

import logging

from fastapi import HTTPException

from backend import db

from . import POLICY, connection, emit, enabled, planner, verify
from .connectors import REGISTRY, Stale, Unavailable, check
from .discovery import discover, sample


def active(d, c):
    return d.one("select * from biz_goals where cid=? and active=1", c["id"])


def clear(d, c):
    return not REGISTRY[c["alias"]].shares_route or not d.one(
        "select id from incidents where run_id=? and closed_at is null", c["run_id"]
    )


def budget(d, c, exclude=""):
    row = d.one(
        "select count(*) total,coalesce(sum(o.started>?),0) recent from biz_operations o join biz_connections b on o.cid=b.id where b.run_id=? and b.org=? and o.inverse=0 and o.id<>?",
        db.now() - 600,
        c["run_id"],
        c["org"],
        exclude,
    )
    return row["recent"] < 5 and row["total"] < 20


def allowed(d, c, op):
    cp = op["checkpoint"]
    g = active(d, c)
    a = REGISTRY[c["alias"]]
    req = op["request"]
    return bool(
        enabled()
        and c["run_status"] == "live"
        and c["status"] == "ready"
        and not c["paused"]
        and clear(d, c)
        and c["revision"] == cp["connection_revision"]
        and c["run_revision"] == cp["run_revision"]
        and g
        and g["id"] == cp["goal_id"]
        and g["revision"] == cp["goal_revision"]
        and g["expires"] > db.now()
        and g["actor"] == "operator"
        and g["mode"] in ("fixed", "adaptive")
        and g["policy"] == POLICY == cp["policy"]
        and c["grants"] == [a.tool]
        and req["tool"] == (a.inverse if op["inverse"] else a.tool)
        and cp["action"] == dict(tool=a.tool, amount=req["amount"])
        and type(req["amount"]) is int
        and 1 <= req["amount"] <= a.limit
        and (op["inverse"] or budget(d, c, op["id"]))
    )


def operation(d, fid, cp, a, inverse=False):
    oid = db.uid()
    req = dict(
        operation_id=oid,
        tool=a.inverse if inverse else a.tool,
        amount=cp["action"]["amount"],
        expected_revision=cp["before"]["revision"] + int(inverse),
    )
    d.sql(
        "insert into biz_operations values(?,?,?,?,?,null,'pending',?,?)",
        oid,
        a.cid,
        fid,
        db.dump(cp),
        db.dump(req),
        inverse,
        db.now(),
    )
    return d.one("select * from biz_operations where id=?", oid)


def end(d, c, op, state, reason, refs):
    fid = op["fid"]
    d.sql("update biz_operations set status=? where id=?", state, op["id"])
    d.sql(
        "update biz_flows set state=?,reason=?,updated=? where id=?",
        state,
        reason,
        db.iso(),
        fid,
    )
    d.sql("update biz_goals set cooldown=3,streak=0 where cid=?", c["id"])
    if state == "escalated":
        d.sql(
            "update biz_connections set status='blocked',paused=1,reason=?,revision=revision+1,grants_json='[]' where id=?",
            reason,
            c["id"],
        )
    emit(d, c, "workflow." + state, state, fid, refs)


def dispatch(e, a, op):
    req = op["request"]
    with db.tx(e, True) as d:
        c = connection(d, a.cid)
        if not allowed(d, c, op):
            end(
                d,
                c,
                op,
                "escalated" if op["inverse"] else "denied",
                "Authorization changed",
                [],
            )
            return
    try:
        if op["inverse"]:
            a.compensate(op["checkpoint"], req["expected_revision"], op["id"])
        else:
            a.apply(op["checkpoint"]["action"], req["expected_revision"], op["id"])
    except Stale:
        with db.tx(e, True) as d:
            end(
                d,
                c,
                op,
                "escalated" if op["inverse"] else "denied",
                "Revision changed before dispatch",
                [],
            )
            d.sql("update biz_goals set last_input=null where cid=?", a.cid)
        return
    except Unavailable:
        pass
    reconcile(e, a, op)


def reconcile(e, a, op):
    cp = op["checkpoint"]
    a.focus_on(cp["before"])
    receipt = None
    reads = []
    try:
        receipt = a.read_receipt(op["id"])
        for _ in range(2):
            reads.append(a.verify_inputs())
        passed, reason = verify.inspect(a, op, receipt, reads)
    except (Unavailable, ValueError, TypeError, KeyError):
        passed, reason = None, "Cannot verify provider state"
    inverse = None
    with db.tx(e, True) as d:
        c = connection(d, a.cid)
        if not d.one(
            "select id from biz_operations where cid=? and id=? and status='pending'",
            a.cid,
            op["id"],
        ):
            return
        refs = [
            sample(d, c, s, "restore" if op["inverse"] else "verification")
            for s in reads
        ]
        if receipt:
            d.sql(
                "update biz_operations set receipt_json=? where id=?",
                db.dump(receipt),
                op["id"],
            )
            emit(d, c, "workflow.applied", "receipt", op["fid"], refs)
        d.sql(
            "insert into biz_checks values(?,?,?,?,?,?)",
            db.uid(),
            op["id"],
            db.dump(refs),
            passed,
            reason,
            db.iso(),
        )
        if passed is None or not allowed(d, c, op):
            end(
                d,
                c,
                op,
                "escalated",
                reason if passed is None else "Stopped or revoked during execution",
                refs,
            )
            return
        if op["inverse"]:
            end(d, c, op, "compensated" if passed else "escalated", reason, refs)
            return
        from backend.learning import business_result

        business_result(d, c, op, passed, refs)
        if passed:
            end(d, c, op, "verified", reason, refs)
        else:
            d.sql("update biz_operations set status='failed' where id=?", op["id"])
            d.sql(
                "update biz_flows set state='restoring',reason=? where id=?",
                reason,
                op["fid"],
            )
            inverse = operation(d, op["fid"], cp, a, True)
            emit(d, c, "workflow.changed", "restoring", op["fid"], refs)
    if inverse:
        dispatch(e, a, inverse)


def history(d, c, g, s):
    from backend.learning import business_history

    return business_history(d, planner.bucket(c, g, s))


def execute(e, a, c, g, p):
    latest = a.snapshot()
    with db.tx(e, True) as d:
        fresh = connection(d, a.cid)
        goal = active(d, fresh)
        if (
            not goal
            or fresh["revision"] != c["revision"]
            or goal["revision"] != g["revision"]
        ):
            return
        refs = p["evidence"]
        rows = d.rows(
            "select * from biz_samples where cid=? and kind='monitor' order by rowid desc limit 2",
            a.cid,
        )
        fid = db.uid()
        why = p["reason"]
        state = "proposed"
        try:
            check(
                len(rows) == 2
                and refs == [x["id"] for x in reversed(rows)]
                and rows[0]["created"] != rows[1]["created"]
            )
            check(all(a.metric(x["reading"]["state"]) > goal["target"] for x in rows))
            check(
                latest == rows[0]["reading"]
                and clear(d, fresh)
                and not fresh["paused"]
                and fresh["run_status"] == "live"
            )
            if not p["workflow"]:
                state = "abstained"
            else:
                planner.validate(
                    a,
                    fresh,
                    goal,
                    latest,
                    refs,
                    p["workflow"],
                    history(d, c, g, latest),
                )
                if g["mode"] in ("observe", "preview"):
                    state = g["mode"]
                elif not budget(d, fresh):
                    state, why = (
                        "denied",
                        "Five changes per ten minutes or total budget reached",
                    )
                    d.sql(
                        "update biz_goals set cooldown=3,streak=0 where id=?", g["id"]
                    )
                else:
                    state = "executing"
        except (Unavailable, ValueError, KeyError, TypeError):
            state, why = "denied", "Stale state or invalid workflow"
        d.sql(
            "insert into biz_flows values(?,?,?,?,?,?,?,?)",
            fid,
            a.cid,
            g["id"],
            state,
            why,
            db.dump(p),
            db.iso(),
            db.iso(),
        )
        emit(d, c, "workflow.proposed", "proposed", fid, refs)
        if state != "executing":
            emit(
                d,
                c,
                "workflow.denied"
                if state in ("denied", "abstained")
                else "workflow.changed",
                state,
                fid,
                refs,
            )
            return
        cp = dict(
            **p["workflow"], before=latest, target=g["target"], metric=g["metric"]
        )
        op = operation(d, fid, cp, a)
        if not allowed(d, fresh, op):
            end(d, c, op, "denied", "Grant expired or scope changed", refs)
            return
    dispatch(e, a, op)


def observe(e, c, a):
    s = a.snapshot()
    with db.tx(e, True) as d:
        fresh = connection(d, a.cid)
        if fresh["revision"] != c["revision"]:
            return
        sample(d, c, s, "monitor")
        d.sql(
            "update biz_connections set contact=?,reason='' where id=?", db.iso(), a.cid
        )
        g = active(d, c)
        if not g:
            return
        if g["expires"] <= db.now():
            d.sql(
                "update biz_goals set active=0,revision=revision+1 where id=?", g["id"]
            )
            d.sql(
                "update biz_connections set grants_json='[]',revision=revision+1 where id=?",
                a.cid,
            )
            emit(d, c, "business.changed", "expired")
            return
        breached = a.metric(s["state"]) > g["target"]
        watch = (
            breached
            and not fresh["paused"]
            and fresh["run_status"] == "live"
            and clear(d, c)
            and not g["cooldown"]
        )
        rows = d.rows(
            "select * from biz_samples where cid=? and kind='monitor' order by rowid desc limit 2",
            a.cid,
        )
        now = rows[0]["created"]
        streak = (g["streak"] + int(g["last_seen"] != now)) if watch else 0
        if (
            watch
            and len(rows) > 1
            and rows[0]["reading"].get("route") != rows[1]["reading"].get("route")
        ):
            streak = 1
        fingerprint = db.dump([s["state"], s.get("route"), s.get("sku"), g["revision"]])
        d.sql(
            "update biz_goals set streak=?,last_seen=?,cooldown=max(0,cooldown-1),last_input=case when ? then last_input else null end where id=?",
            streak,
            now,
            breached,
            g["id"],
        )
        if streak < 2 or fingerprint == g["last_input"]:
            return
        refs = [x["id"] for x in reversed(rows)]
        emit(d, c, "goal.breached", "breached", evidence=refs)
        p = planner.compile_plan(a, c, g, s, refs, history(d, c, g, s))
        if not p["workflow"] or g["mode"] in ("observe", "preview"):
            d.sql("update biz_goals set last_input=? where id=?", fingerprint, g["id"])
    p["provider"] = (
        planner.explain(e, c, p) if g["mode"] == "adaptive" else "Local rules"
    )
    execute(e, a, c, g, p)


def cycle(e, cid, adapter=None, force=False):
    if not enabled():
        return
    with db.tx(e, True) as d:
        c = connection(d, cid)
        if c["lease"] > db.now() or (not force and c["due"] > db.now()):
            return
        if c["status"] == "ready" and c["reason"] and not c["paused"]:
            d.sql("update biz_goals set streak=0 where cid=?", cid)
        d.sql(
            "update biz_connections set lease=?,due=? where id=?",
            db.now() + 30,
            db.now() + db.P["tick_seconds"],
            cid,
        )
        pending = d.one(
            "select * from biz_operations where cid=? and status='pending'", cid
        )
    try:
        a = adapter or REGISTRY[c["alias"]](e, c)
        if pending:
            reconcile(e, a, pending)
        elif c["status"] == "discovering":
            discover(e, c, a)
        elif c["status"] == "ready":
            observe(e, c, a)
    except (Unavailable, TypeError, KeyError, ValueError, IndexError, HTTPException):
        with db.tx(e, True) as d:
            d.sql(
                "update biz_connections set status=case when status='discovering' then 'error' else status end,reason='Unknown input or service unavailable' where id=?",
                cid,
            )
            d.sql("update biz_goals set streak=0 where cid=?", cid)
            emit(d, c, "business.changed", "unknown")
    finally:
        with db.tx(e, True) as d:
            d.sql("update biz_connections set lease=0 where id=?", cid)


def poll(e, r=None):
    if not enabled():
        return
    with db.tx(e) as d:
        items = d.rows(
            "select b.id from biz_connections b join runs r on b.run_id=r.id where b.org=? and b.org=r.org_id and (r.namespace='demo' or r.namespace glob 'judge-*') and ((? is null and exists(select 1 from biz_operations o where o.cid=b.id and o.status='pending')) or (b.run_id=? and b.status in ('discovering','ready')))",
            db.ORG,
            r,
            r,
        )
    for x in items:
        try:
            cycle(e, x["id"])
        except Exception:
            logging.error("Business cycle interrupted. Review pending operations.")


def pending_route(e, r):
    if not enabled():
        return False
    with db.tx(e) as d:
        return any(
            REGISTRY[x["alias"]].shares_route
            for x in d.rows(
                "select c.alias from biz_operations o join biz_connections c on o.cid=c.id where c.run_id=? and c.org=? and o.status='pending'",
                r,
                db.ORG,
            )
        )
