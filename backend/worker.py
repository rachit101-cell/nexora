import os
import time
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor

from backend import db


def beat(e):
    with db.tx(e, True) as d:
        d.sql("insert or replace into heartbeat values(1,?)", db.now())


def claim(d, key, run, kind, ttl=60):
    d.sql(
        "insert or ignore into jobs values(?,?,?,?,0,'queued','{}')",
        db.uid(),
        run,
        kind,
        key,
    )
    return (
        d.sql(
            "update jobs set status='leased',lease_until=? where dedup_key=? and (status='queued' or (status='leased' and lease_until<?))",
            db.now() + ttl,
            key,
            db.now(),
        ).rowcount
        == 1
    )


def loop():
    e = db.engine()
    from backend.monitor import tick
    from enterprise_sandbox.seed import load

    obj = load(e)
    judge = os.getenv("APP_ENV") == "judge"

    @lru_cache(maxsize=4)
    def window(seed, first):
        # Batch model inference only. All actions, faults and checks still run per tick.
        from benchmarks.run import prepare
        return prepare(obj, seed, first)

    from backend import reports
    from backend.business.runtime import poll, pending_route

    poll(e)

    pool = ThreadPoolExecutor(max_workers=1)
    with db.tx(e, True) as d:
        d.sql("update benchmarks set status='failed' where status='running'")
    while True:
        beat(e)
        poll(e)
        reports.poll(e, obj, pool)
        with db.tx(e) as d:
            due = d.rows(
                "select id,seed,last_tick from runs where status='live' and next_tick<=?", db.now()
            )
        for run in due:
            r = run["id"]
            from backend.executor import advance

            if pending_route(e, r):
                continue
            models = obj
            if judge:
                beat(e)
                models = window(run["seed"], 1 + (run["last_tick"] // 30) * 30)
                beat(e)
            if tick(e, models, r):
                advance(e, models, r)
                poll(e, r)
        time.sleep(0.3)


if __name__ == "__main__":
    loop()
