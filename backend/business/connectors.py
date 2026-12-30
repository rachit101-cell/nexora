"""Only installed sandbox adapters. No endpoint, script or credential from a plan."""

import copy
import json
import math
import re
from typing import Protocol

import httpx

from backend import db
from enterprise_sandbox.services import support_window


class Unavailable(Exception):
    pass


class Stale(Unavailable):
    pass


class Connector(Protocol):
    def discover(self) -> dict: ...
    def snapshot(self) -> dict: ...
    def candidates(self, goal: dict, snapshot: dict) -> range: ...
    def simulate(self, action: dict, snapshot: dict) -> dict: ...
    def apply(
        self, action: dict, expected_revision: int, operation_id: str
    ) -> dict: ...
    def read_receipt(self, operation_id: str) -> dict | None: ...
    def verify_inputs(self) -> dict: ...
    def compensate(
        self, checkpoint: dict, expected_revision: int, operation_id: str
    ) -> dict: ...


def check(ok):
    if not ok:
        raise Unavailable("Invalid or unavailable sandbox evidence")


def natural(n):
    return type(n) is int and 0 <= n <= 10**12


class Adapter:
    shares_route = False

    def focus_on(self, checkpoint):
        pass

    def protected(self, before, after, inverse):
        return True

    def __init__(self, e, c):
        self.e, self.c, self.cid = e, c, c["id"]

    def discover(self):
        return copy.deepcopy(self.catalog)

    def verify_inputs(self):
        return self.snapshot()

    def candidates(self, goal, snapshot):
        return range(1, self.limit + 1)

    def simulate(self, action, snapshot):
        check(set(action) == {"tool", "amount"} and action["tool"] == self.tool)
        q = action["amount"]
        check(natural(q) and 1 <= q <= self.limit)
        return self.move(copy.deepcopy(snapshot["state"]), q)

    def apply(self, action, expected_revision, operation_id):
        check(action["tool"] == self.tool and set(action) == {"tool", "amount"})
        return self.dispatch(
            dict(
                **action, expected_revision=expected_revision, operation_id=operation_id
            )
        )

    def compensate(self, checkpoint, expected_revision, operation_id):
        return self.dispatch(
            dict(
                tool=self.inverse,
                amount=checkpoint["action"]["amount"],
                expected_revision=expected_revision,
                operation_id=operation_id,
            )
        )


def catalog(alias):
    raw = json.loads(
        (db.ROOT / "contracts" / ("business-" + alias + ".json")).read_text()
    )
    raw.pop("initial")
    return raw


def payload(a, req):
    check(set(req) == {"expected_revision", "operation_id", "tool", "amount"})
    check(
        type(req["tool"]) is str
        and req["tool"] in (a.tool, a.inverse)
        and natural(req["amount"])
        and 1 <= req["amount"] <= a.limit
        and natural(req["expected_revision"])
        and re.fullmatch("[a-f0-9]{20}", req["operation_id"])
    )


def owned(d, a):
    from . import connection

    return connection(d, a.cid)


def record(a, req):
    """Persist idempotent sandbox mutations with an atomic local fence."""
    payload(a, req)
    with db.tx(a.e, True) as d:
        c = owned(d, a)
        prior = d.one(
            "select * from biz_receipts where cid=? and op=?",
            a.cid,
            req["operation_id"],
        )
        if prior:
            check(prior["request"] == req)
            return prior["result"]
        op = d.one(
            "select * from biz_operations where cid=? and id=? and status='pending'",
            a.cid,
            req["operation_id"],
        )
        check(
            op
            and op["request"] == req
            and bool(op["inverse"]) == (req["tool"] == a.inverse)
        )
        from .runtime import allowed

        if not allowed(d, c, op):
            raise Stale("Permission or route changed")
        state = a.local(d)
        if "sku" in op["checkpoint"]["before"]:
            state = a.local(d, op["checkpoint"]["before"]["sku"])
        if state["revision"] != req["expected_revision"]:
            raise Stale("Stale sandbox")
        result, data = a.updated(d, state, req["amount"] * (-1 if op["inverse"] else 1))
        d.sql(
            "insert or replace into biz_state values(?,?,?)",
            a.cid,
            result["revision"],
            db.dump(data),
        )
        d.sql(
            "insert into biz_receipts values(?,?,?,?)",
            a.cid,
            req["operation_id"],
            db.dump(req),
            db.dump(result),
        )
        return result


class Retail(Adapter):
    shares_route = True

    def focus_on(self, checkpoint):
        self.focus = checkpoint.get("sku")

    def protected(self, before, after, inverse):
        if "sku" not in before:
            return True
        if after["sku"] != before["sku"] or after["source"] != before["source"]:
            raise Unavailable("Changed retail scope")
        ds = after["downstream"]
        return (
            sum(after["state"][k] for k in ("reserve", "shelf"))
            == sum(before["state"][k] for k in ("reserve", "shelf"))
            and ds["recommendations"]
            == [k for k, n in enumerate(ds["support"]) if n > 0]
            and (not inverse or ds == before["downstream"])
        )

    catalog = catalog("retail")
    tool, inverse, limit = "allocate", "release", 10

    def metric(self, s):
        check(
            all(natural(s[k]) for k in ("forecast", "shelf", "reserve"))
            and s["reserve"] >= 10
        )
        return max(0, s["forecast"] - s["shelf"])

    def move(self, s, q):
        self.metric(s)
        s.update(shelf=s["shelf"] + q, reserve=s["reserve"] - q)
        self.metric(s)
        return s

    def local(self, d, sku=None):
        c = owned(d, self)
        r = c["run_id"]
        rows = {
            x["model_id"]: x
            for x in d.rows(
                "select o.* from observations o join runs r on r.id=o.run_id and r.last_tick=o.tick where o.run_id=?",
                r,
            )
        }
        check(len(rows) >= 4 and all(x["valid"] for x in rows.values()))
        demand, inv = rows["demand"], rows["inventory"]["metrics"]
        check(
            demand["revision"]
            == d.sql(
                "select revision from routes where run_id=? and model_id='demand'", r
            ).scalar()
        )
        check(demand["metrics"]["mae"] is not None and inv["capacity_ok"])
        ledger = d.one("select * from biz_state where cid=?", self.cid)
        extra = ledger["data"] if ledger else [0] * 32
        rev = (ledger["revision"] % 1000 if ledger else 0) + demand["tick"] * 1000
        return self.project(demand, inv, extra, rev, sku)

    def project(self, demand, inv, extra, rev, sku=None):
        allocation = [x + y for x, y in zip(inv["allocation"], extra, strict=True)]
        shelves = [x + y for x, y in zip(inv["stock"], allocation, strict=True)]
        forecasts = [math.ceil(f) for f in demand["metrics"]["forecast"]]
        gaps = [max(0, f - s) for f, s in zip(forecasts, shelves, strict=True)]
        if sku is None:
            sku = max(range(32), key=lambda k: (0 < gaps[k] <= 12, gaps[k], -k))
        state = dict(
            forecast=forecasts[sku], shelf=shelves[sku], reserve=25 - sum(extra)
        )
        support = support_window(dict(inv, allocation=allocation))
        return dict(
            revision=rev,
            state=state,
            sku=sku,
            route=demand["revision"],
            source=demand["id"],
            metrics={"shortage": self.metric(state)},
            downstream=dict(
                support=support["surplus"],
                recommendations=[k for k, n in enumerate(support["surplus"]) if n > 0],
            ),
        )

    def updated(self, d, snapshot, q):
        row = d.one("select data_json from biz_state where cid=?", self.cid)
        extra = row["data"] if row else [0] * 32
        k = snapshot["sku"]
        extra[k] += q
        check(extra[k] >= 0)
        self.move(snapshot["state"].copy(), q)
        demand = d.one(
            "select * from observations where id=? and run_id=?",
            snapshot["source"],
            self.c["run_id"],
        )
        inv = d.one(
            "select metrics_json from observations where run_id=? and tick=? and model_id='inventory'",
            self.c["run_id"],
            demand["tick"],
        )["metrics"]
        return self.project(demand, inv, extra, snapshot["revision"] + 1, k), extra

    def snapshot(self):
        with db.tx(self.e) as d:
            return self.local(d)

    def verify_inputs(self):
        with db.tx(self.e) as d:
            return self.local(d, getattr(self, "focus", None))

    def dispatch(self, req):
        return record(self, req)

    def read_receipt(self, operation_id):
        with db.tx(self.e) as d:
            owned(d, self)
            row = d.one(
                "select result_json from biz_receipts where cid=? and op=?",
                self.cid,
                operation_id,
            )
            return row and row["result"]


class SaaS(Adapter):
    catalog = catalog("saas")
    tool, inverse, limit = "scale_up", "scale_down", 2

    def __init__(self, e, c, fixture_port=None):
        super().__init__(e, c)
        self.url = None
        if fixture_port is not None:
            check(type(fixture_port) is int and 1024 <= fixture_port <= 65535)
            self.url, self.headers = f"http://127.0.0.1:{fixture_port}/saas", {}

    def metric(self, s):
        check(
            set(s) == {"arrival_rate", "workers"}
            and all(natural(v) for v in s.values())
            and 1 <= s["workers"] <= 5
        )
        return max(0, s["arrival_rate"] - 10 * s["workers"])

    def move(self, s, q):
        self.metric(s)
        s["workers"] += q
        self.metric(s)
        return s

    def local(self, d):
        owned(d, self)
        row = d.one("select * from biz_state where cid=?", self.cid)
        s = row["data"] if row else dict(arrival_rate=37, workers=2)
        return dict(
            revision=row["revision"] if row else 1,
            state=s,
            metrics={"backlog_growth": self.metric(s)},
        )

    def updated(self, d, snapshot, q):
        s = self.move(snapshot["state"].copy(), q)
        return dict(
            revision=snapshot["revision"] + 1,
            state=s,
            metrics={"backlog_growth": self.metric(s)},
        ), s

    def request(self, path, body=None):
        if self.url is None:
            from .service import endpoint

            self.url, self.headers = endpoint(self.e, self.cid)
        try:
            if not hasattr(self.e, "biz_client"):
                self.e.biz_client = httpx.Client(
                    trust_env=False, timeout=1.5, follow_redirects=False
                )
            with self.e.biz_client.stream(
                "POST" if body else "GET",
                self.url + "/" + path,
                json=body,
                headers={**self.headers, "accept-encoding": "identity"},
            ) as res:
                if res.status_code == 404 and path.startswith("receipts/"):
                    return None
                if res.status_code == 409:
                    raise Stale("Provider revision changed")
                check(
                    res.status_code == 200
                    and res.headers.get("content-encoding", "identity") == "identity"
                )
                data = bytearray()
                for chunk in res.iter_raw():
                    check(len(data) + len(chunk) <= 16384)
                    data.extend(chunk)
                out = json.loads(data)
                if path == "catalog":
                    return out
                check(
                    set(out) == {"revision", "state", "metrics"}
                    and natural(out["revision"])
                    and out["revision"] > 0
                    and db.dump(out["metrics"])
                    == db.dump({"backlog_growth": self.metric(out["state"])})
                )
                return out
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            TypeError,
            RecursionError,
        ) as exc:
            raise Unavailable("SaaS unavailable or malformed response") from exc

    def discover(self):
        return self.request("catalog")

    def snapshot(self):
        return self.request("snapshot")

    def dispatch(self, req):
        payload(self, req)
        return self.request("act", req)

    def read_receipt(self, operation_id):
        check(re.fullmatch("[a-f0-9]{20}", operation_id))
        return self.request("receipts/" + operation_id)


REGISTRY = {"retail": Retail, "saas": SaaS}
