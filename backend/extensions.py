"""Run-bound predictions and external observation ingestion."""

import hashlib
import re
import secrets
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from backend import db, gemini
from backend.db import dump, iso, tx, uid


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,47}$")]
ID = Annotated[str, Field(pattern=r"^[a-f0-9]{20}$")]


class Registration(Strict):
    run_id: ID
    name: Name
    adapter: Literal["external_regressor", "external_classifier"]
    version: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,31}$")


class Sample(Strict):
    run_id: ID
    integration_id: ID
    samples: int = Field(ge=1, le=1000000)
    latency_ms: float = Field(ge=0, le=600000)
    error_rate: float = Field(ge=0, le=1)


class Churn(Strict):
    inactive_days: int = Field(ge=0, le=90)
    orders_90d: int = Field(ge=0, le=500)
    tickets_90d: int = Field(ge=0, le=100)


class Support(Strict):
    sku: int = Field(ge=0, le=31)
    use_gemini: bool = False


class Demand(Strict):
    sku: int = Field(ge=0, le=31)
    weekday: int = Field(ge=0, le=6)
    promotion: bool
    price_multiplier: float = Field(ge=0.8, le=1.2)


class Fraud(Strict):
    amount: float = Field(ge=0, le=1000000)
    orders: int = Field(ge=0, le=10000)
    account_days: int = Field(ge=0, le=50000)


def issue(e, r, revoke=False):
    if not re.fullmatch("[0-9a-f]{20}", r):
        raise ValueError("Invalid run")
    with tx(e, True) as d:
        if not d.one("select id from runs where id=? and org_id=?", r, db.ORG):
            raise ValueError("Unknown run")
        d.sql("delete from sdk_access where run_id=?", r)
        token = None
        if not revoke:
            token = "nx_" + secrets.token_urlsafe(32)
            d.sql(
                "insert into sdk_access values(?,?,?)",
                r,
                hashlib.sha256(token.encode()).hexdigest(),
                iso(),
            )
        d.audit("local-admin", "revoke SDK" if revoke else "issue SDK", r)
        d.emit(r, "run.changed", sdk_enabled=not revoke)
        return token


def authenticate(e, token):
    with tx(e) as d:
        return d.sql(
            "select run_id from sdk_access where digest=?",
            hashlib.sha256(token.encode()).hexdigest(),
        ).scalar()


def overview(d, r):
    models = d.rows(
        "select * from integrations where run_id=? order by rowid desc limit 50", r
    )
    for m in models:
        m["latest"] = d.one(
            "select * from telemetry where integration_id=? order by rowid desc limit 1",
            m["id"],
        )
    return dict(
        provider=gemini.status(),
        requests_used=d.sql(
            "select count(*) from provider_calls where run_id=?", r
        ).scalar(),
        limit=gemini.LIMIT,
        external=models,
    )


def local_prediction(obj, model, body, version):
    import numpy as np

    from enterprise_sandbox.seed import features

    if model == "churn":
        x = [[body.inactive_days, body.orders_90d, body.tickets_90d]]
        return dict(
            probability=float(obj["churn"].predict_proba(x)[0, 1]), horizon_days=30
        )
    if model == "fraud":
        return dict(
            anomaly_score=float(
                obj["fraud"].score_samples(
                    [[body.amount, body.orders, body.account_days]]
                )[0]
            )
        )
    x = np.array([[body.sku, body.weekday, int(body.promotion), body.price_multiplier]])
    return dict(
        forecast=float(obj["models"][version].predict(features(obj["encoder"], x))[0]),
        scope="clean fitted model",
    )


def mount(api, e, mutate, getrun, page, fail):
    @lru_cache(maxsize=1)
    def artifact():
        from enterprise_sandbox.seed import load

        return load(e)

    def scope(q, r, operator=False):
        if q.state.role == "service":
            if q.state.sdk_run != r:
                fail(404, "Unknown run")
        elif not (operator and q.state.role == "operator"):
            fail(403, "SDK token required")

    @api.post("/models", status_code=201)
    def register(q: Request, body: Registration):
        def create(d):
            scope(q, body.run_id)
            run = getrun(d, body.run_id)
            if run["status"] != "live":
                fail(409, "Run paused")
            if body.adapter not in db.EXT["adapters"]:
                fail(403, "Unsupported adapter")
            old = d.one(
                "select * from integrations where run_id=? and name=? and version=?",
                body.run_id,
                body.name,
                body.version,
            )
            if old:
                if old["adapter"] != body.adapter:
                    fail(409, "Adapter conflict")
                return old
            if (
                d.sql(
                    "select count(*) from integrations where run_id=?", body.run_id
                ).scalar()
                >= 50
            ):
                fail(429, "Adapter limit")
            id = uid()
            d.sql(
                "insert into integrations values(?,?,?,?,?,?)",
                id,
                body.run_id,
                body.adapter,
                body.name,
                body.version,
                iso(),
            )
            d.emit(body.run_id, "run.changed", integration_id=id)
            return d.one("select * from integrations where id=?", id)

        return mutate(q, body, create, "service")

    @api.post("/telemetry", status_code=201)
    def ingest(q: Request, body: Sample):
        def save(d):
            scope(q, body.run_id)
            if getrun(d, body.run_id)["status"] != "live":
                fail(409, "Run paused")
            if not d.one(
                "select id from integrations where id=? and run_id=?",
                body.integration_id,
                body.run_id,
            ):
                fail(404, "Unknown integration")
            if (
                d.sql(
                    "select count(*) from telemetry where integration_id=? and julianday(created_at)>=julianday('now','-1 minute')",
                    body.integration_id,
                ).scalar()
                >= 120
            ):
                fail(429, "Sample limit")
            id = uid()
            d.sql(
                "insert into telemetry values(?,?,?,?,?,?)",
                id,
                body.integration_id,
                body.samples,
                body.latency_ms,
                body.error_rate,
                iso(),
            )
            d.emit(
                body.run_id,
                "observation.saved",
                external=True,
                integration_id=body.integration_id,
                evidence_ids=[id],
            )
            return dict(id=id, status="recorded")

        return mutate(q, body, save, "service")

    @api.get("/runs/{r}/integrations")
    def integrations(r: str):
        with tx(e) as d:
            getrun(d, r)
            return page(overview(d, r)["external"])

    @api.post("/runs/{r}/predict/{model_id}")
    def predict(
        q: Request,
        r: str,
        model_id: Literal["support", "churn", "demand", "fraud"],
        body: Support | Churn | Demand | Fraud,
    ):
        scope(q, r, True)
        if not isinstance(
            body,
            dict(support=Support, churn=Churn, demand=Demand, fraud=Fraud)[model_id],
        ):
            fail(422, "Mismatched model inputs")
        if isinstance(body, Support) and body.use_gemini and q.state.role != "operator":
            fail(403, "Cloud support is operator only")
        # Check the cache before performing inference, and reserve this key during a remote call.
        key = q.headers["idempotency-key"]
        identity = (q.state.principal, q.url.path, key)
        fingerprint = dump(body.model_dump())
        with tx(e, True) as d:
            old = d.one(
                "select * from requests where actor=? and path=? and key=?", *identity
            )
            if old:
                if old["fingerprint"] != fingerprint:
                    fail(409, "Key already used")
                if not old["response"]:
                    fail(409, "Request pending. Use a new key if interrupted.")
                import json

                return json.loads(old["response"])
            run = getrun(d, r)
            rt = d.one(
                "select * from routes where run_id=? and model_id=?", r, model_id
            )
            if not rt:
                fail(404, "Model unavailable in this graph")
            if run["status"] != "live":
                fail(409, "Resume run before prediction")
            if model_id == "support":
                inv = d.one(
                    "select * from observations where run_id=? and tick=? and model_id='inventory'",
                    r,
                    run["last_tick"],
                )
                live_rev = d.sql(
                    "select revision from routes where run_id=? and model_id='demand'",
                    r,
                ).scalar()
                if not inv or not inv["valid"] or inv["revision"] != live_rev:
                    fail(409, "Waiting for fresh inventory")
            d.sql("insert into requests values(?,?,?,?,'')", *identity, fingerprint)
        if model_id == "support":
            result = gemini.support(e, r, inv["metrics"], body.sku, body.use_gemini)
            result.update(observation_id=inv["id"], tick=inv["tick"])
        else:
            result = local_prediction(artifact(), model_id, body, rt["version"])
        result.update(model_id=model_id, version=rt["version"], run_id=r)
        with tx(e, True) as d:
            if getrun(d, r)["revision"] != run["revision"]:
                fail(409, "Run changed during prediction")
            d.sql(
                "update requests set response=? where actor=? and path=? and key=?",
                dump(result),
                *identity,
            )
            d.audit(q.state.principal, "predict." + model_id, r)
            d.emit(
                r,
                "prediction.finished",
                model_id=model_id,
                mode=result.get("mode", "CPU"),
            )
        return result
