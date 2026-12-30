import json
import os
import secrets
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parents[1]


def load_local_settings():
    # Optional provider credentials are read on demand so a native operator can disable them immediately.
    for name, value in dotenv_values(ROOT / ".env", encoding="utf-8-sig").items():
        if (
            name not in {"PLANNER_MODE", "GEMINI_API_KEY", "GEMINI_MODEL"}
            and value is not None
        ):
            os.environ.setdefault(name, value)


load_local_settings()
for k in ["OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"]:
    os.environ[k] = "1"
ORG = "retail-demo"
P = json.loads((ROOT / "contracts/policy.json").read_text())
G = json.loads((ROOT / "contracts/enterprise.json").read_text())
BASE = G
EXT = json.loads((ROOT / "contracts/extensions.json").read_text())
G = dict(BASE, nodes=BASE["nodes"] + EXT["nodes"], edges=BASE["edges"] + EXT["edges"])
ART = ROOT / os.getenv("ARTIFACT_DIR", "data/artifacts")


def uid():
    return secrets.token_hex(10)


def now():
    return time.time()


def iso():
    return datetime.fromtimestamp(now(), UTC).isoformat()


def dump(x):
    return json.dumps(x, allow_nan=False, sort_keys=True)


def engine(url=None):
    url = url or os.getenv("DATABASE_URL", "sqlite:///./data/nexora.db")
    if not url.startswith("sqlite:///"):
        raise ValueError("SQLite required")
    path = ROOT / url[10:]
    path.parent.mkdir(exist_ok=True, parents=True)
    e = create_engine("sqlite:///" + str(path))

    @event.listens_for(e, "connect")
    def setup(conn, _):
        conn.execute("pragma foreign_keys=on")
        conn.execute("pragma busy_timeout=5000")
        conn.execute("pragma journal_mode=wal")

    return e


class Store:
    def __init__(self, c):
        self.c = c

    def sql(self, s, *args):
        return self.c.exec_driver_sql(s, args)

    def rows(self, s, *args):
        return [
            {
                k.removesuffix("_json"): json.loads(v)
                if k.endswith("_json") and v
                else v
                for k, v in row.items()
            }
            for row in self.sql(s, *args).mappings()
        ]

    def one(self, s, *args):
        return next(iter(self.rows(s, *args)), None)

    def emit(self, r, kind, i=None, **kw):
        self.sql(
            "insert into events(run_id,incident_id,kind,data_json,created_at) values(?,?,?,?,?)",
            r,
            i,
            kind,
            dump(kw),
            iso(),
        )

    def audit(self, user, op, res, result="ok"):
        self.sql(
            "insert into audit values(?,?,?,?,?,?,?)",
            uid(),
            ORG,
            user,
            op,
            res,
            result,
            iso(),
        )


@contextmanager
def tx(e, write=False):
    with e.begin() as c:
        if write:
            # Only retry acquisition. No request handler or tool body has run yet.
            for attempt in range(2):
                try:
                    c.exec_driver_sql("BEGIN IMMEDIATE")
                    break
                except OperationalError as exc:
                    if attempt or "locked" not in str(exc.orig).lower():
                        raise
                    time.sleep(0.05)
        yield Store(c)


def create_run(d, seed=42, mode="adaptive", review=False, namespace="demo"):
    r = uid()
    d.sql("insert or ignore into policies values(?,?,?)", ORG, P["version"], dump(P))
    if (
        d.one("select config_json from policies where version=?", P["version"])[
            "config"
        ]
        != P
    ):
        raise ValueError("Policy revision conflict")
    d.sql(
        "insert into runs(id,org_id,seed,mode,graph_revision,policy_version,status,next_tick,created_at,namespace,review) values(?,?,?,?,2,?,'live',?,?,?,?)",
        r,
        ORG,
        seed,
        mode,
        P["version"],
        now(),
        iso(),
        namespace,
        review,
    )
    d.sql("insert into routes select ?,id,active_version,'{}',1 from models", r)
    d.emit(r, "run.changed", status="live")
    return dict(id=r, status="live", revision=1)


def replay(d, r, after):
    return [
        dict(
            schema=1,
            seq=x["seq"],
            run_id=r,
            incident_id=x["incident_id"],
            kind=x["kind"],
            at=x["created_at"],
            **x["data"],
        )
        for x in d.rows(
            "select * from events where run_id=? and seq>? order by seq limit 100",
            r,
            after,
        )
    ]
