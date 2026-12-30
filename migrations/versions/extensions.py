from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute(
        "CREATE TABLE provider_calls(id TEXT PRIMARY KEY,run_id REFERENCES runs(id),purpose TEXT,created_at TEXT)"
    )
    op.execute("CREATE INDEX provider_usage ON provider_calls(run_id)")
    op.execute(
        "CREATE TABLE sdk_access(run_id PRIMARY KEY REFERENCES runs(id),digest TEXT UNIQUE,created_at TEXT)"
    )
    op.execute(
        "CREATE TABLE integrations(id TEXT PRIMARY KEY,run_id REFERENCES runs(id),adapter TEXT,name TEXT,version TEXT,created_at TEXT,UNIQUE(run_id,name,version))"
    )
    op.execute(
        "CREATE TABLE telemetry(id TEXT PRIMARY KEY,integration_id REFERENCES integrations(id),samples INTEGER,latency_ms REAL,error_rate REAL,created_at TEXT)"
    )
    op.execute("CREATE INDEX integration_samples ON telemetry(integration_id)")


def downgrade():
    raise RuntimeError("Restore the previous backup to preserve telemetry.")
