"""Hosted API boundaries with a disposable database and ephemeral credentials."""

import hashlib
import secrets

import pytest


@pytest.mark.parametrize("origin,secret", [("http://example.test", "x" * 48),
                                           ("https://example.test", "")])
def test_hosted_requires_https_and_secret(e, monkeypatch, origin, secret):
    from backend.main import create_app

    monkeypatch.setenv("APP_ENV", "hosted")
    monkeypatch.setenv("ORIGIN", origin)
    monkeypatch.setenv("SESSION_SECRET", secret)
    with pytest.raises(RuntimeError, match="Missing hosted configuration"):
        create_app(e)


def test_hosted_readiness_and_isolation(e, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import worker
    from backend.main import create_app

    origin = "https://example.test"
    secret = secrets.token_urlsafe(48)
    monkeypatch.setenv("APP_ENV", "hosted")
    monkeypatch.setenv("ORIGIN", origin)
    monkeypatch.setenv("SESSION_SECRET", secret)
    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")
    with TestClient(create_app(e), base_url=origin) as client:
        root = "/api/v1"
        worker.beat(e)
        assert client.get(root + "/ready").status_code == 200
        assert client.get(root + "/runs").status_code == 401
        response = client.get(
            root + "/session", headers={"X-Nexora": "1", "host": "testserver"}
        )
        assert response.status_code == 403 and not response.cookies
        token = hashlib.sha256((secret + "viewer").encode()).hexdigest()
        client.headers.update({"Authorization": "Bearer " + token})
        assert client.get(root + "/runs").status_code == 200
        assert client.get(root + "/features").json() == {"business": False}
        assert client.get(root + "/business/workflows").status_code == 404
        assert client.post(
            root + "/runs",
            json={"seed": 42, "mode": "observe"},
            headers={"Idempotency-Key": "viewer-denied"},
        ).status_code == 403
