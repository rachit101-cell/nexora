import json

import httpx
import pytest

from backend import agents, db, extensions, gemini, monitor
from sdk import Client
from tests.test_agents import incident


def test_six_nodes(e, retail, fleet):
    result = monitor.tick(e, fleet, retail, True)
    assert len(result) == 6
    assert result["churn"]["parents"] == []
    assert result["support"]["parents"] == [result["inventory"]["id"]]
    assert (
        sorted(result["recommend"]["metrics"]["products"])
        == result["support"]["metrics"]["available_skus"]
    )
    assert 0.5 < fleet["meta"]["churn"]["roc_auc"] < 1
    assert len(result["churn"]["metrics"]["probabilities"]) == 32
    with db.tx(e) as d:
        d.sql("update runs set graph_revision=1")
        d.sql("delete from routes where model_id in ('churn','support')")
    assert len(monitor.tick(e, fleet, retail, True)) == 4


def test_sdk(e, client, retail, fleet, monkeypatch):
    token = extensions.issue(e, retail)

    def forward(request):
        return client.request(
            request.method,
            request.url.path,
            content=request.content,
            headers=dict(request.headers),
        )

    transport = httpx.MockTransport(forward)
    monkeypatch.setattr("enterprise_sandbox.seed.load", lambda _: fleet)
    with Client(retail, token, transport=transport) as sdk:
        mid = sdk.register("new-orders", "v3")
        assert sdk.register("new-orders", "v3") == mid
        assert sdk.observe(mid, lambda: 42) == 42
        with pytest.raises(ValueError):
            sdk.observe(mid, lambda: (_ for _ in ()).throw(ValueError("private-data")))
        x = client.get(f"/api/v1/runs/{retail}/integrations").json()
        assert x["items"][0]["latest"]["error_rate"] == 1 and "private-data" not in str(
            x
        )
        report = dict(samples=50, latency_ms=15, error_rate=0.02, key="same")
        assert sdk.report(mid, **report) == sdk.report(mid, **report)
        with pytest.raises(httpx.HTTPStatusError):
            sdk.report(mid, **dict(report, samples=51))
        with pytest.raises(httpx.HTTPStatusError):
            sdk.register("model", "1", "shell")
        with db.tx(e) as d:
            other = db.create_run(d)["id"]
            assert len(d.rows("select * from telemetry")) == 3
            assert not d.rows("select * from actions")
        with Client(other, token, transport=transport) as foreign:
            with pytest.raises(httpx.HTTPStatusError):
                foreign.register("foreign", "1")
        monitor.tick(e, fleet, retail, True)
        assert sdk.predict("support", sku=1)["tool"] == "lookup_availability"
        with pytest.raises(httpx.HTTPStatusError):
            sdk.predict("support", sku=1, use_gemini=True)
        assert (
            0
            < sdk.predict("churn", inactive_days=4, orders_90d=2, tickets_90d=1)[
                "probability"
            ]
            < 1
        )
        assert (
            sdk.predict(
                "demand", sku=9, weekday=2, promotion=True, price_multiplier=1.1
            )["forecast"]
            > 0
        )
        assert (
            sdk.predict("fraud", amount=10, orders=1, account_days=50)["anomaly_score"]
            < 0
        )
        assert sdk.http.get("runs").status_code == 403
        extensions.issue(e, retail, True)
        with pytest.raises(httpx.HTTPStatusError):
            sdk.register("denied", "1")


@pytest.mark.parametrize("mode", ["valid", "bad-id", "abstain", "timeout", "missing"])
def test_planner(e, fleet, retail, monkeypatch, mode):
    with db.tx(e) as d:
        d.sql("update runs set seed=40")
    i = incident(e, fleet, retail)
    monkeypatch.setenv("PLANNER_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "" if mode == "missing" else "unit-test")
    calls = []

    async def fake(model, body):
        calls.append(body)
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        assert "forecast_bias" not in str(data) and "unit-test" not in str(data)
        if mode == "timeout":
            raise httpx.ReadTimeout("unavailable")
        return dict(
            text=json.dumps(
                dict(
                    ranked_ids=[] if mode == "abstain" else ["restore_checkpoint"],
                    abstain=mode == "abstain",
                    evidence_ids=["bogus"]
                    if mode == "bad-id"
                    else data["evidence_ids"][:1],
                    summary="Respect inventory constraints.",
                )
            )
        )

    monkeypatch.setattr(gemini, "send", fake)
    a = agents.coordinate(e, fleet, i["id"], True)
    with db.tx(e) as d:
        dec = d.one("select * from decisions")
        assert dec["selected"] == {
            "valid": "restore_checkpoint",
            "abstain": "abstain",
        }.get(mode, "switch_version")
        assert ("Gemini •" in dec["reason"]) == (mode in ["valid", "abstain"])
        assert bool(a) == (mode != "abstain")
        assert len(calls) == {"missing": 0, "timeout": 2}.get(mode, 1)
        assert d.sql("select count(*) from provider_calls").scalar() == len(calls)
        assert not d.rows("select * from checkpoints")


def test_support_tool(client, e, fleet, retail, monkeypatch):
    monkeypatch.setenv("PLANNER_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test")
    seen = []

    async def fake(model, body):
        seen.append(body)
        return {"functionCall": {"name": "lookup_availability", "args": {"sku": 4}}}

    monkeypatch.setattr(gemini, "send", fake)
    p = f"/api/v1/runs/{retail}/predict/support"
    body = {"sku": 4, "use_gemini": True}
    assert client.post(p, json=body).status_code == 409
    result = monitor.tick(e, fleet, retail, True)
    res = client.post(p, json=body)
    assert res.status_code == 200, res.text
    assert res.json()["mode"].startswith("Gemini")
    assert res.json()["units"] == result["support"]["metrics"]["surplus"][4]
    assert res.json() == client.post(p, json=body).json()
    assert len(seen) == 1
    mismatch = client.post(
        p, json=dict(body, sku=5), headers={"Idempotency-Key": "mismatch"}
    ).json()
    assert mismatch["sku"] == 5 and "invalid tool" in mismatch["mode"]
    for _ in range(gemini.LIMIT):
        gemini.reserve(e, retail, "support")
    assert not gemini.reserve(e, retail, "support")
    assert (
        client.post(
            "/api/v1/models",
            json=dict(
                run_id=retail, adapter="external_regressor", name="stock", version="v1"
            ),
        ).status_code
        == 403
    )
    assert client.get("/api/v1/session?role=service").status_code == 403


def test_native_settings_and_transport(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.setattr(db, "ROOT", tmp_path)
    for name in ("PLANNER_MODE", "GEMINI_API_KEY", "GEMINI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert not gemini.status()["enabled"]
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=unit-test\nPLANNER_MODE=gemini\n")
    assert gemini.status()["enabled"]
    assert "unit-test" not in str(gemini.status())

    def handler(request):
        assert request.headers["x-goog-api-key"] == "unit-test"
        assert (
            str(request.url)
            == f"https://generativelanguage.googleapis.com/v1beta/models/{gemini.MODEL}:generateContent"
        )
        assert json.loads(request.content) == {"contents": []}
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}
                ]
            },
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    assert asyncio.run(gemini.send(gemini.MODEL, {"contents": []})) == {"text": "ok"}
    path.write_text("PLANNER_MODE=rules\n")
    assert not gemini.status()["enabled"]
