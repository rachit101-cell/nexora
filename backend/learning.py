from backend import agents, db


def learn(d, i, dec, a, reward):
    key = dec["score"]["bucket"]
    strategy = dec["selected"]
    if not d.sql(
        "insert or ignore into outcomes values(?,?,?,?,?,?)",
        a["id"],
        key,
        strategy,
        reward,
        1000 * (db.now() - a["started"]),
        db.iso(),
    ).rowcount:
        return False
    d.sql(
        "insert into strategy_stats values(?,?,?,1,?) on conflict(bucket,strategy) do update set successes=successes+excluded.successes,trials=trials+1,updated_at=excluded.updated_at",
        key,
        strategy,
        reward,
        db.iso(),
    )
    after = agents.rank(
        d,
        key,
        strategy,
        next(x["cost_ms"] for x in dec["candidates"] if x["strategy"] == strategy),
    )
    agents.message(d, i, "learner", "coordinator", "reward", reward=reward, after=after)
    d.emit(
        i["run_id"],
        "learning.updated",
        i["id"],
        strategy=strategy,
        reward=reward,
        after=after,
    )
    rows = d.rows(
        "select distinct incident_id,recorded_at from outcomes join actions on actions.id=action_id join decisions on decisions.id=decision_id where bucket=? order by recorded_at",
        key,
    )
    if len(rows) >= 3:
        d.sql(
            "insert or replace into patterns values(?,?,?,?,?)",
            db.uid(),
            key,
            db.dump(dict(count=len(rows), ids=[x["incident_id"] for x in rows[-100:]])),
            rows[0]["recorded_at"],
            rows[-1]["recorded_at"],
        )
    return True


def business_history(d, key):
    return {
        x["strategy"]: (x["successes"], x["trials"])
        for x in d.rows("select * from strategy_stats where bucket=?", key)
    }


def business_result(d, c, op, passed, refs):
    """Update the same smoothed rate ledger as v1 with a separate key space."""
    from backend.business import emit

    plan = d.one(
        "select plan_json from biz_flows where id=? and cid=?", op["fid"], c["id"]
    )["plan"]
    key = plan["bucket"]
    strategy = str(op["request"]["amount"])
    s, n = business_history(d, key).get(strategy, (0, 0))
    delta = 0.20 * ((s + int(passed) + 1) / (n + 3) - (s + 1) / (n + 2))
    if not d.sql(
        "insert or ignore into biz_rewards values(?,?,?,?,?)",
        op["id"],
        key,
        int(passed),
        db.iso(),
        delta,
    ).rowcount:
        return
    d.sql(
        "insert into strategy_stats values(?,?,?,1,?) on conflict(bucket,strategy) do update set successes=successes+excluded.successes,trials=trials+1,updated_at=excluded.updated_at",
        key,
        strategy,
        int(passed),
        db.iso(),
    )
    emit(d, c, "business.learned", "pass" if passed else "failed", op["fid"], refs)
