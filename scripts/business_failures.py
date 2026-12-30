"""Feed only to the isolated nexora-v2 worker over stdin for test records."""

import os

from backend import db
from backend.business.connectors import SaaS

if "RetryLoad" not in globals():
    from benchmarks.business_fixture import RetryLoad

from backend.business import connection, runtime
from backend.business.connectors import Unavailable
from backend.business.discovery import discover

assert os.getenv("ORIGIN") == "http://localhost:3210" and runtime.enabled()
e = db.engine()


def isolated():
    with db.tx(e, True) as d:
        r = db.create_run(d)["id"]
        d.sql("update runs set next_tick=? where id=?", db.now() + 300, r)
        cid = db.uid()
        d.sql(
            "insert into biz_connections(id,run_id,org,alias,status) values(?,?,?,'saas','discovering')",
            cid,
            r,
            db.ORG,
        )
        return connection(d, cid)


c = isolated()
a = RetryLoad(e, c)
with db.tx(e, True) as d:
    d.sql(
        "insert into biz_state values(?,1,?)",
        a.cid,
        db.dump(dict(workers=2, arrival_rate=28)),
    )
discover(e, c, a)
with db.tx(e, True) as d:
    d.sql(
        "update biz_connections set grants_json=? where id=?",
        db.dump(["scale_up"]),
        a.cid,
    )
    d.sql(
        "insert into biz_goals(id,cid,metric,units,target,priority,direction,active,mode,policy,actor,expires) values(?,?,'backlog_growth','jobs_per_tick',0,1,'at_most',1,'adaptive','sandbox-1','operator',?)",
        db.uid(),
        a.cid,
        db.now() + 90,
    )
for _ in range(2):
    runtime.cycle(e, a.cid, a, True)
with db.tx(e, True) as d:
    f = d.one("select id,state from biz_flows where cid=?", a.cid)
    assert f["state"] == "compensated"
    d.sql("update runs set status='paused' where id=?", c["run_id"])
    d.sql("update biz_connections set paused=1,grants_json='[]' where id=?", a.cid)
    d.sql("update biz_goals set active=0 where cid=?", a.cid)
    print(c["run_id"], f["id"])
c = isolated()


class Offline(SaaS):
    def discover(self):
        raise Unavailable("Fixture outage")


runtime.cycle(e, c["id"], Offline(e, c), True)
with db.tx(e, True) as d:
    d.sql("update runs set status='paused' where id=?", c["run_id"])
    print(c["run_id"])
