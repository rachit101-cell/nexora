"""Read-only online backup, upgrade and restore into disposable SQLite paths."""

import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config


def legacy(d):
    return {
        table: d.execute("select count(*) from " + table).fetchone()[0]
        for table in (
            "runs",
            "incidents",
            "actions",
            "observations",
            "routes",
            "outcomes",
        )
    }, d.execute("select * from routes order by rowid").fetchall()


def responses():
    from backend import db
    from backend.main import create_app
    from fastapi.testclient import TestClient
    engine=db.engine()
    try:
        with TestClient(create_app(engine),headers={"X-Nexora":"1"}) as client:
            client.get("/api/v1/session").raise_for_status()
            root="/api/v1/runs"
            data=client.get(root).raise_for_status().json()
            results=[data]
            for r in data["items"][:3]:
                for suffix in ("","/models","/graph","/incidents","/memory","/policy"):
                    results.append(client.get(root+"/"+r["id"]+suffix).raise_for_status().json())
            return results
    finally:
        engine.dispose()

os.environ.update(APP_ENV="local",NEXORA_BUSINESS_V2="0",PLANNER_MODE="rules",SESSION_SECRET=os.urandom(32).hex())
with tempfile.TemporaryDirectory() as folder:
    base = Path(folder)
    src = Path("data/nexora.db")
    if not src.exists():
        os.environ["DATABASE_URL"] = "sqlite:///" + str(base / "old.db")
        command.upgrade(Config("alembic.ini"), "002")
        src = base / "old.db"
    with (
        closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as live,
        closing(sqlite3.connect(base / "copy.db")) as copy,
        closing(sqlite3.connect(base / "backup.db")) as backup,
    ):
        live.backup(copy)
        copy.backup(backup)
        before = legacy(copy)
        assert copy.execute("select version_num from alembic_version").fetchone() == (
            "002",
        )
        os.environ["DATABASE_URL"] = "sqlite:///" + str(base / "copy.db")
        original=responses()
        command.upgrade(Config("alembic.ini"), "head")
        assert responses()==original
        print("Identical flag-off API responses",len(original))
        assert legacy(copy) == before and copy.execute(
            "select version_num from alembic_version"
        ).fetchone() == ("003",)
        backup.backup(copy)
        assert legacy(copy) == before and copy.execute(
            "select version_num from alembic_version"
        ).fetchone() == ("002",)
        print("Verified 002 -> 003 -> restored 002", before[0])
