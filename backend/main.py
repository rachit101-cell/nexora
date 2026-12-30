import asyncio
import hashlib
import json
import os
import secrets
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from itsdangerous import BadData, URLSafeTimedSerializer
from pydantic import BaseModel, Field

from backend import db
from backend.db import dump, tx, uid


class Input(BaseModel, extra="forbid", strict=True):
    pass


class Run(Input):
    seed: int = Field(ge=0, le=2147483647)
    mode: Literal["observe", "fixed", "adaptive"]
    review: bool = False


class Pause(Input):
    paused: bool
    expected_revision: int


def fail(status, message):
    raise HTTPException(status, message)


def page(rows, cursor=0):
    return dict(items=rows[:100], next_cursor=cursor + 100 if len(rows) > 100 else None)


def getrun(d, r):
    return d.one("select * from runs where id=? and org_id=?", r, db.ORG) or fail(
        404, "Run unavailable"
    )


def create_app(engine=None):
    e = engine or db.engine()
    local = os.getenv("APP_ENV", "local") == "local"
    origin = os.getenv("ORIGIN", "http://localhost:3000")
    secret = os.getenv("SESSION_SECRET") or ""
    roles = ["operator", "viewer", "reviewer"]
    if not local and (
        len(secret) < 32
        or not origin.startswith("https://")
        or not db.P.get("allowed_actions")
    ):
        raise RuntimeError("Missing hosted configuration")
    if not secret:
        path = db.ROOT / "data/local.key"
        path.parent.mkdir(exist_ok=True)
        if not path.exists():
            with path.open("x") as f:
                f.write(secrets.token_urlsafe(48))
        secret = path.read_text().strip()
    signer = URLSafeTimedSerializer(secret)
    tokens = {
        hashlib.sha256((secret + role).encode()).hexdigest(): role for role in roles
    }
    judge = os.getenv("APP_ENV") == "judge"
    if judge:
        from backend.judge import credentials
        expected = credentials(origin, secret)
    app = FastAPI(title="Nexora")
    api = APIRouter(prefix="/api/v1")

    def error(q, status, msg):
        return JSONResponse(
            dict(
                error=dict(
                    code={
                        409: "STALE_REVISION",
                        403: "DENIED",
                        401: "UNAUTHENTICATED",
                        422: "INVALID",
                    }.get(status, "REQUEST_ERROR"),
                    message=msg,
                    request_id=q.state.rid,
                    retryable=status >= 500,
                )
            ),
            status_code=status,
        )

    @app.exception_handler(HTTPException)
    async def http(q, err):
        return error(q, err.status_code, err.detail)

    @app.exception_handler(RequestValidationError)
    async def validation(q, err):
        return error(q, 422, "Invalid request")

    @app.middleware("http")
    async def access(q: Request, call_next):
        q.state.rid = uid()
        path = q.url.path
        if judge and path not in ("/api/v1/health", "/api/v1/ready"):
            supplied = q.headers.get("authorization", "").encode()
            if not secrets.compare_digest(expected, supplied):
                return JSONResponse(
                    {"detail": "Judge sign-in required"}, status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="NEXORA"', "Cache-Control": "no-store"},
                )
            if q.method == "POST" and path == "/api/v1/benchmarks":
                return error(q, 403, "Use the recorded comparison on this demo")
        if (not judge or path.startswith("/api/")) and path not in [
            "/api/v1/health",
            "/api/v1/ready",
            "/api/v1/session",
            "/docs",
            "/openapi.json",
            "/docs/oauth2-redirect",
        ]:
            auth = q.headers.get("authorization", "")
            role = tokens.get(auth[7:]) if auth.startswith("Bearer ") else None
            if auth.startswith("Bearer nx_"):
                from backend.extensions import authenticate

                r = authenticate(e, auth[7:])
                if not r:
                    return error(q, 401, "Unknown SDK credential")
                if q.method != "POST" or not (
                    path in ("/api/v1/models", "/api/v1/telemetry")
                    or path.startswith(f"/api/v1/runs/{r}/predict/")
                ):
                    return error(q, 403, "SDK scope denied")
                role = "service"
                q.state.sdk_run = r
            if not role:
                try:
                    role = signer.loads(q.cookies.get("nx", ""), max_age=28800)
                except BadData:
                    return error(q, 401, "Sign in required")
                if q.method == "POST" and (
                    q.headers.get("origin") != origin
                    or q.headers.get("x-nexora") != "1"
                ):
                    return error(q, 403, "Invalid origin")
            if role not in roles and role != "service":
                return error(q, 403, "Invalid session")
            q.state.role = role
            q.state.principal = "sdk:" + q.state.sdk_run if role == "service" else role
        if q.method == "POST":
            if (
                not q.headers.get("content-length", "").isdigit()
                or int(q.headers["content-length"]) > 8192
            ):
                return error(q, 413, "Invalid size")
            if not 1 <= len(q.headers.get("idempotency-key", "")) <= 128:
                return error(q, 422, "Idempotency-Key required")
        res = await call_next(q)
        res.headers["X-Request-ID"] = q.state.rid
        res.headers["Cache-Control"] = (
            "no-store, no-transform" if path.endswith("/events") else "no-store"
        )
        if judge:
            res.headers["X-Frame-Options"] = "DENY"
            res.headers["Referrer-Policy"] = "same-origin"
            res.headers["X-Content-Type-Options"] = "nosniff"
        return res

    @api.get("/session")
    def session(q: Request, role: str = "operator"):
        if judge:
            if role != "operator" or q.headers.get("x-nexora") != "1":
                fail(403, "Only the judge operator session is available")
        elif (
            not local
            or role not in roles
            or q.headers.get("x-nexora") != "1"
            or q.headers.get("host")
            not in (
                "localhost:3000",
                "localhost:3100",
                "api:8000",
                "127.0.0.1:8000",
                "testserver",
            )
        ):
            fail(403, "Local bootstrap only")
        res = JSONResponse(dict(role=role))
        res.set_cookie(
            "nx",
            signer.dumps(role),
            httponly=True,
            samesite="strict",
            max_age=28800,
            secure=origin.startswith("https"),
        )
        return res

    def mutate(q, body, fn, required="operator"):
        actor = q.state.principal
        path = q.url.path
        key = q.headers["idempotency-key"]
        fp = dump(body.model_dump())
        try:
            with tx(e, True) as d:
                if q.state.role != required:
                    fail(403, "Role denied")
                old = d.one(
                    "select * from requests where actor=? and path=? and key=?",
                    actor,
                    path,
                    key,
                )
                if old:
                    if old["fingerprint"] != fp:
                        fail(409, "Key already used")
                    return json.loads(old["response"])
                result = fn(d)
                d.sql(
                    "insert into requests values(?,?,?,?,?)",
                    actor,
                    path,
                    key,
                    fp,
                    dump(result),
                )
                d.audit(
                    actor,
                    path,
                    result.get("id", key[:8]) if "id" in result else q.state.rid,
                )
                return result
        except HTTPException as err:
            with tx(e, True) as d:
                d.audit(actor, path, q.state.rid, str(err.status_code))
            raise

    @api.get("/health")
    def health():
        return {"status": "ok"}

    @api.get("/ready")
    def ready():
        try:
            with tx(e) as d:
                last = d.sql("select at from heartbeat").scalar()
                live = bool(last and db.now() - last < (60 if judge else 15))
                return JSONResponse(
                    dict(database=True, worker=live, heartbeat=last),
                    200 if live else 503,
                )
        except Exception:
            return JSONResponse(dict(database=False, worker=False), 503)

    @api.post("/runs", status_code=201)
    def start(q: Request, body: Run):
        def add(d):
            if judge and body.review:
                fail(403, "Reviewer mode is unavailable in the shared demo")
            if d.sql("select count(*) from runs where status='live'").scalar() >= 8:
                fail(429, "Pause another run first")
            return db.create_run(d, **body.model_dump())

        return mutate(q, body, add)

    @api.get("/runs")
    def runs(cursor: int = 0, compact: bool = False):
        with tx(e) as d:
            return page(
                d.rows(
                    "select * from runs where ?=0 or namespace not glob 'judge-*' or rowid="
                    "(select max(rowid) from runs where namespace glob 'judge-*') "
                    "order by rowid desc limit 101 offset ?",
                    int(compact),
                    cursor,
                ),
                cursor,
            )

    @api.get("/runs/{r}")
    def snapshot(r: str):
        with tx(e) as d:
            return dict(
                **getrun(d, r),
                extensions=extensions.overview(d, r),
                summary=d.one(
                    "select count(*) incidents from incidents where run_id=?", r
                ),
            )

    @api.post("/runs/{r}/pause")
    def pause(q: Request, r: str, body: Pause):
        def change(d):
            run = getrun(d, r)
            if run["namespace"].startswith("judge-") and not body.paused:
                from backend.business import latest_demo

                if latest_demo(d)["id"] != r:
                    fail(409, "This demo has ended. Open the latest judge demo.")
                if (
                    run["status"] == "paused"
                    and d.sql("select count(*) from runs where status='live'").scalar()
                    >= 8
                ):
                    fail(429, "Pause another run first")
            return change_status(d, r, body)

        return mutate(q, body, change)

    def change_status(d, r, body):
        status = "paused" if body.paused else "live"
        if not d.sql(
            "update runs set status=?,revision=revision+1 where id=? and revision=?",
            status,
            r,
            body.expected_revision,
        ).rowcount:
            fail(409, "Refresh run")
        if body.paused:
            from backend import executor

            for pending in d.rows(
                "select id from incidents where run_id=? and state in ('executing','awaiting_review')",
                r,
            ):
                i, _, _, a = executor.context(d, pending["id"])
                d.sql(
                    "update approvals set verdict='cancelled' where action_ref=? and verdict='pending'",
                    a["id"],
                )
                executor.escalate(d, i, a, "Operator stop cancelled pending action")
            d.sql(
                "update jobs set status='cancelled' where run_id=? and status in ('queued','leased')",
                r,
            )
        d.emit(r, "run.changed", status=status)
        return getrun(d, r)

    @api.get("/runs/{r}/events")
    async def events(q: Request, r: str, after: int = 0):
        with tx(e) as d:
            getrun(d, r)

        async def stream(seq):
            ping = 0
            while not await q.is_disconnected():
                with tx(e) as d:
                    batch = db.replay(d, r, seq)
                for item in batch:
                    seq = item["seq"]
                    yield f"id: {seq}\nevent: {item['kind']}\ndata: {dump(item)}\n\n"
                if db.now() >= ping:
                    yield ": heartbeat\n\n"
                    ping = db.now() + 15
                await asyncio.sleep(0.5)

        last = q.headers.get("last-event-id", "0")
        return StreamingResponse(
            stream(max(after, int(last) if last.isdigit() else 0)),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    from backend.views import mount

    mount(api, e, mutate, getrun, page, fail)
    from backend import reports

    reports.mount(api, e, mutate, page, fail)
    from backend import extensions

    extensions.mount(api, e, mutate, getrun, page, fail)
    from backend.business import enabled

    @api.get("/features")
    def features():
        result = {"business": enabled()}
        showcase = db.ROOT / "data/showcase.json"
        if judge and showcase.is_file():
            result["showcase"] = json.loads(showcase.read_text(encoding="utf8"))
        return result

    if enabled():
        from backend.business.api import mount as business_routes

        business_routes(api, e, mutate, getrun, page)
        from backend.business.demo import mount as demo_routes

        demo_routes(api, mutate, change_status, Pause)
    app.include_router(api)
    if judge:
        from backend.judge import mount_ui
        mount_ui(app)
    return app


app = create_app()
