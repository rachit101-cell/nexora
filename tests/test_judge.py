"""Hosted judge mode uses a shared credential and an origin-bound operator session."""
import secrets

import pytest
from fastapi.testclient import TestClient


def test_judge_workspace(e, monkeypatch):
    from backend.main import create_app

    origin = "https://demo.example"
    monkeypatch.setenv("APP_ENV", "judge")
    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")
    monkeypatch.setenv("ORIGIN", origin)
    secret = secrets.token_urlsafe(48)
    monkeypatch.setenv("SESSION_SECRET", secret)
    for invalid in ("", "short", secret):
        monkeypatch.setenv("JUDGE_PASSWORD", invalid)
        with pytest.raises(RuntimeError):
            create_app(e)
    password = secrets.token_urlsafe(32)
    monkeypatch.setenv("JUDGE_PASSWORD", password)
    with TestClient(create_app(e), base_url=origin) as client:
        root = "/api/v1"
        assert client.get(root + "/health").status_code == 200
        for path in ["/", "/_next/test", "/docs", root + "/runs", root + "/session"]:
            assert client.get(path).status_code == 401
        client.auth = ("judge", "incorrect")
        assert client.get(root + "/session").status_code == 401
        client.auth = ("judge", password)
        client.headers.update({"X-Nexora": "1", "Idempotency-Key": "trial"})
        assert client.get(root + "/runs").status_code == 401
        assert client.get(root + "/session?role=reviewer").status_code == 403
        response = client.get(root + "/session")
        assert response.json() == {"role": "operator"}
        assert "secure" in response.headers["set-cookie"].lower()
        assert client.get(root + "/features").json() == {"business": True}
        payload = dict(seed=42, mode="adaptive")
        assert client.post(root + "/runs", json=payload).status_code == 403
        client.headers.update({"Origin": origin})
        assert client.post(root + "/benchmarks", json={}).status_code == 403
        assert client.post(root + "/runs", json=payload).status_code == 201
        client.auth = None
        assert client.get(root + "/runs").status_code == 401

def test_judge_batch_matches_real_models_across_windows(fleet):
    from benchmarks.run import prepare
    from enterprise_sandbox.fleet import execute, live

    for seed, start in [(42, 1), (42, 31), (99, 61)]:
        batched = prepare(fleet, seed, start)
        for sample in [live(fleet, seed, start), live(fleet, seed, start + 29),
                       fleet["days"][170], fleet["days"][205]]:
            for version in ("v1", "v2"):
                route = dict(version=version, revision=1)
                for fault in (None, "forecast_bias"):
                    actual = execute(batched, sample, route, fault)
                    expected = execute(fleet, sample, route, fault)
                    for key in expected:
                        assert actual[key]["metrics"] == expected[key]["metrics"]
