from backend import db

from . import connection, emit
from .connectors import check


def sample(d, c, s, kind):
    key = db.uid()
    d.sql(
        "insert into biz_samples values(?,?,?,?,?)",
        key,
        c["id"],
        db.iso(),
        db.dump(s),
        kind,
    )
    return key


def discover(e, c, a):
    raw = a.discover()
    expected = a.catalog
    check(type(raw) == dict and set(raw) == set(expected))
    check(
        all(
            db.dump(raw[x]) == db.dump(expected[x])
            for x in ("schema", "domain", "units", "goal", "bounds")
        )
    )
    fields = raw["resources"]
    check(
        type(fields) == list
        and len(fields) == len(set(fields))
        and set(fields) <= set(expected["resources"])
    )
    check(
        type(raw["edges"]) == list
        and all(
            edge in expected["edges"] and all(k in fields for k in edge)
            for edge in raw["edges"]
        )
    )
    check(type(raw["tools"]) == dict)
    ready = (
        set(fields) == set(expected["resources"])
        and sorted(raw["edges"]) == sorted(expected["edges"])
        and all(raw["tools"].get(k) == v for k, v in expected["tools"].items())
    )
    warnings = (
        [] if ready else ["Missing resources or capability. Activation suspended."]
    )
    if raw["tools"] != expected["tools"]:
        warnings.append("Unrecognized tools disabled")
    s = a.snapshot() if ready else None
    cid = c["id"]
    with db.tx(e, True) as d:
        current = connection(d, cid)
        if current["revision"] != c["revision"]:
            return
        rev = current["graph_revision"] + 1
        d.sql("update biz_resources set available=0 where cid=?", cid)
        ids = {}
        nodes = []
        for k in fields:
            row = d.one(
                "select id from biz_resources where cid=? and external=?", cid, k
            )
            ids[k] = row["id"] if row else db.uid()
            d.sql(
                "insert into biz_resources values(?,?,?,1,?) on conflict(cid,external) do update set revision=excluded.revision,available=1",
                cid,
                k,
                ids[k],
                rev,
            )
            nodes.append(
                dict(
                    id=ids[k],
                    name=k,
                    unit={
                        "workers": "workers",
                        "recommendations": "SKU set",
                        "support": "items",
                    }.get(k, raw["units"]),
                    source=c["alias"],
                    kind="metric" if k == raw["goal"]["metric"] else "resource",
                )
            )
        graph = dict(
            nodes=nodes,
            links=[
                dict(
                    source=ids[x],
                    destination=ids[y],
                    relation="feeds",
                    provenance="declared",
                )
                for x, y in raw["edges"]
            ],
            suggested=raw["goal"],
            capabilities=[a.tool] if ready else [],
            bounds=raw["bounds"],
            units=raw["units"],
            warnings=warnings,
        )
        d.sql(
            "insert into biz_graphs values(?,?,?,?)", cid, rev, db.dump(graph), db.iso()
        )
        d.sql(
            "update biz_connections set graph_revision=?,revision=revision+1,status=?,contact=?,reason='',grants_json='[]' where id=?",
            rev,
            "ready" if ready else "incomplete",
            db.iso(),
            cid,
        )
        d.sql(
            "update biz_goals set active=0,streak=0,revision=revision+1 where cid=? and active=1",
            cid,
        )
        emit(
            d,
            c,
            "business.discovered",
            "ready" if ready else "incomplete",
            evidence=[sample(d, c, s, "discovery")] if s else [],
        )
