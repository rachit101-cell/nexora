import pytest
from alembic import command
from alembic.config import Config

from backend import db


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("PLANNER_MODE", "rules")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.1-flash-lite")


@pytest.fixture
def e(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db"))
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("SESSION_SECRET", "tests-only")
    for _ in range(2):
        command.upgrade(Config("alembic.ini"), "head")
    engine = db.engine()
    yield engine
    engine.dispose()


@pytest.fixture
def client(e):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    c = TestClient(
        create_app(e),
        headers={
            "Origin": "http://localhost:3000",
            "X-Nexora": "1",
            "Idempotency-Key": "one",
        },
    )
    c.get("/api/v1/session")
    return c


@pytest.fixture(scope="session")
def fleet(tmp_path_factory):
    from enterprise_sandbox.seed import train

    return train()


@pytest.fixture
def retail(e, fleet, tmp_path):
    import joblib

    from enterprise_sandbox.seed import seed

    joblib.dump(fleet, tmp_path / "retail-42.joblib")
    seed(e, 42, tmp_path)
    with db.tx(e) as d:
        return db.create_run(d)["id"]


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    monkeypatch.setenv("PLANNER_MODE", "rules")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
