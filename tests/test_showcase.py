def test_showcase(e, fleet, monkeypatch, tmp_path):
    import joblib
    from enterprise_sandbox.seed import seed
    joblib.dump(fleet, tmp_path / "retail-42.joblib")
    seed(e, 42, tmp_path)
    from backend.showcase import record
    from benchmarks.run import prepare
    from backend import db
    import pytest
    monkeypatch.setenv("NEXORA_BUSINESS_V2", "1")
    models = prepare(fleet, 42)
    result = record(e, models)
    for key in ("repair", "retail", "saas"):
        assert result[key]["before"] > result[key]["after"]
    for key in ("retail", "saas"):
        assert len(result[key]["samples"]) >= 20
    with db.tx(e) as d:
        assert d.sql("select count(*) from biz_samples").scalar() >= 40
    with pytest.raises(RuntimeError, match="pristine"):
        record(e, models)
