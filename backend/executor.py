from backend import agents, db, verifier, worker
from backend.db import P, dump, iso, tx, uid
from backend.monitor import route


def context(d, id):
    i = d.one("select * from incidents where id=?", id)
    run = d.one("select * from runs where id=?", i["run_id"])
    dec = d.one("select * from decisions where incident_id=? order by rowid desc", id)
    a = d.one("select * from actions where decision_id=?", dec["id"]) if dec else None
    return i, run, dec, a


def cas(d, r, current, next_route):
    if not d.sql(
        "update routes set version=?,config_json=?,revision=? where run_id=? and model_id='demand' and version=? and revision=?",
        next_route["version"],
        dump(next_route["config"]),
        next_route["revision"],
        r,
        current["version"],
        current["revision"],
    ).rowcount:
        raise ValueError("Stale route")


def finish(d, i, a, status):
    d.sql("update jobs set status=? where dedup_key=?", status, a["id"])
    d.sql("update actions set status=? where id=?", status, a["id"])
    d.emit(i["run_id"], "action.finished", i["id"], action=a["id"], status=status)
    d.audit("executor", status, a["id"])


def escalate(d, i, a, reason, stop=False):
    finish(d, i, a, "rejected" if not stop else "unsafe")
    if stop:
        d.sql(
            "update runs set status='paused',revision=revision+1 where id=?",
            i["run_id"],
        )
        d.emit(i["run_id"], "run.changed", status="paused")
    agents.move(d, i, "escalated", "executor", "coordinator", reason=reason)


def apply(e, id):
    with tx(e, True) as d:
        i, run, dec, a = context(d, id)
        r = run["id"]
        if run["status"] != "live" or i["state"] not in (
            "executing",
            "awaiting_review",
        ):
            return
        if a["expires"] <= db.now():
            return escalate(d, i, a, "Authorization expired")
        if i["state"] == "awaiting_review":
            return
        current = route(d, r)
        job = d.one("select * from jobs where dedup_key=?", a["id"])
        st = dec["selected"]
        caps = d.one("select capabilities_json from models where id='demand'")[
            "capabilities"
        ]
        if not (
            agents.authorized(d, run, i, current)
            and st in P["allowed_actions"]
            and st in caps
            and job
            and job["run_id"] == r
            and job["payload"] == dict(incident=id, revision=i["revision"])
            and a["status"] == "approved"
            and a["attempts"] <= P["max_attempts"]
            and current["revision"] == a["before_revision"]
            and a["target"] == agents.target(current, st)
            and (current["config"] or st == "switch_version")
            and any(
                x["strategy"] == st and x["eligible"] and x["target"] == a["target"]
                for x in dec["candidates"]
            )
            and (
                not run["review"]
                or d.one(
                    "select id from approvals where action_ref=? and verdict='approve' and expires_at>?",
                    a["id"],
                    db.now(),
                )
            )
            and worker.claim(d, a["id"], r, "repair")
        ):
            return escalate(d, i, a, "Stale or unauthorized action")
        cp = uid()
        refs = d.rows(
            "select * from outputs where run_id=? and node not in ('fraud','churn')", r
        )
        d.sql(
            "insert into checkpoints values(?,?,?,?,?)",
            cp,
            id,
            dump(dict(before=current, safe=dict(current, config={}))),
            dump(refs),
            iso(),
        )
        cas(d, r, current, a["target"])
        d.sql(
            "update actions set checkpoint_id=?,after_revision=?,status='applied' where id=?",
            cp,
            a["target"]["revision"],
            a["id"],
        )
        d.audit("executor", st, a["id"])
        agents.move(
            d, i, "verifying", "executor", "verifier", action=a["id"], checkpoint=cp
        )
        return a["id"]


def record(d, i, a, checks):
    for check in checks:
        ref = uid()
        d.sql(
            "insert into verifications values(?,?,?,?,?,?)",
            ref,
            a["id"],
            check["batch"],
            check["status"],
            dump(check),
            iso(),
        )
        d.emit(
            i["run_id"],
            "verification.finished",
            i["id"],
            check=ref,
            status=check["status"],
        )


def reconcile(e, obj, id, virtual=False, broken=False, missing=False):
    with tx(e) as d:
        i, run, dec, a = context(d, id)
        if run["status"] != "live" or i["state"] != "verifying":
            return
        r = run["id"]
        cp = d.one(
            "select * from checkpoints where id=? and incident_id=?",
            a["checkpoint_id"],
            id,
        )
        current = route(d, r)
        match = (
            cp
            and a["status"] == "applied"
            and all(current[k] == v for k, v in a["target"].items())
            and agents.authorized(d, run, i, current)
        )
    if match:
        old = cp["route"]["before"]
        checks = verifier.verify(
            e, obj, run, i, a, old, current, virtual, broken, missing
        )
        passed = all(x["status"] == "pass" for x in checks)
        unknown = any(x["status"] == "unknown" for x in checks)
        if not passed:
            safe = dict(cp["route"]["safe"], revision=current["revision"] + 1)
            restoration = verifier.verify(
                e, obj, run, i, a, old, safe, virtual, False, missing, True
            )
    with tx(e, True) as d:
        latest, live, _, action = context(d, id)
        if (
            live["status"] != "live"
            or live["revision"] != run["revision"]
            or latest["revision"] != i["revision"]
        ):
            return
        if not match or current != route(d, r) or action != a:
            return escalate(d, i, a, "Checkpoint mismatch", True)
        record(d, i, a, checks)
        if unknown:
            waits = d.sql(
                "select count(*) from verifications where action_id=? and status='unknown'",
                a["id"],
            ).scalar()
            if waits < 3 * len(checks):
                return
        if passed:
            finish(d, i, a, "verified")
            agents.move(d, i, "resolved", "verifier", "learner", action=a["id"])
            final = checks
        else:
            agents.move(
                d,
                i,
                "rolling_back",
                "verifier",
                "executor",
                reason="Evidence insufficient" if unknown else "Verification failed",
            )
            cas(d, r, current, safe)
            record(d, i, a, restoration)
            if (
                not all(x["status"] == "pass" for x in restoration)
                or route(d, r) != safe
            ):
                return escalate(d, i, a, "Restoration unverified", True)
            final = restoration
            finish(d, i, a, "restored")
            agents.move(
                d,
                i,
                "escalated",
                "executor",
                "coordinator",
                reason="Safe route restored. Original fault no longer observable.",
            )
        for node, x in final[-1]["outputs"].items():
            if node not in i["evidence"]["affected"]:
                continue
            d.sql("insert or replace into outputs values(?,?,?)", r, node, x["id"])
        if not unknown:
            from backend.learning import learn

            learn(d, i, dec, a, int(passed))


def advance(e, obj, r, virtual=False):
    with tx(e) as d:
        items = d.rows(
            "select * from incidents where run_id=? and closed_at is null", r
        )
    for i in items:
        id = i["id"]
        if i["state"] in ["detected", "planning"]:
            agents.coordinate(e, obj, id, virtual)
        elif i["state"] in ["executing", "awaiting_review"]:
            apply(e, id)
        elif i["state"] == "verifying":
            reconcile(e, obj, id, virtual)
