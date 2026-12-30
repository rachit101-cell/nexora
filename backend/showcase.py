"""Exercise the real sandbox at image build time, using only disposable synthetic data."""
import json
import os
import secrets



def record(engine, models):
    import httpx
    from fastapi.testclient import TestClient
    from backend import db, executor, monitor
    from backend.main import create_app
    from backend.business import runtime

    with db.tx(engine) as d:
        if d.sql("select count(*) from runs").scalar():
            raise RuntimeError("A pristine sandbox is required")
    # Build hosts can be heavily throttled. Give the loopback fixture time to commit.
    with httpx.Client(trust_env=False, timeout=30) as client_http, TestClient(create_app(engine), headers={
        "Origin": "http://localhost:3000", "X-Nexora": "1"
    }) as client:
        engine.biz_client = client_http

        def get(path):
            return client.get("/api/v1" + path).raise_for_status().json()

        def post(path, **payload):
            return client.post("/api/v1" + path, json=payload, headers={
                "Idempotency-Key": db.uid()
            }).raise_for_status().json()

        get("/session")
        run = post("/business/demo/reset", previous=None, revision=None)["id"]
        board = "/business?run_id=" + run
        connections = get(board)["connections"]
        stories = {"run": run}
        for tick in range(1, 26):
            if tick == 3:
                post(f"/runs/{run}/faults", node="demand", kind="forecast_bias", ticks=12)
            monitor.tick(engine, models, run)
            executor.advance(engine, models, run)
            for c in connections:
                runtime.cycle(engine, c["id"], force=True)
            if tick == 8:
                state = get(board)
                for c in state["connections"]:
                    goal = runtime.REGISTRY[c["alias"]].catalog["goal"]
                    g = post("/business/goals", connection_id=c["id"], priority=1, **goal)
                    post(f"/business/goals/{g['id']}/activate", mode="adaptive",
                         expected_revision=g["revision"], policy_version=state["policy"])
            if tick > 8 and len(stories) < 3:
                for row in get("/business/workflows?run_id=" + run)["items"]:
                    c = next(x for x in connections if x["id"] == row["cid"])
                    if row["state"] != "verified" or c["alias"] in stories:
                        continue
                    flow = get("/business/workflows/" + row["id"])
                    op = flow["operations"][0]
                    reads = [x["reading"]["metrics"][flow["plan"]["metric"]]
                             for x in flow["evidence"] if x["id"] in op["evidence"]]
                    if not op["passed"] or len(reads) != 2 or reads[0] != reads[1]:
                        raise RuntimeError("Missing independent verification")
                    stories[c["alias"]] = dict(id=row["id"], before=flow["plan"]["before"], after=reads[0])
                    fresh = next(x for x in get(board)["connections"] if x["id"] == c["id"])
                    path = "/business/connections/" + c["id"]
                    stopped = post(path + "/revoke", expected_revision=fresh["revision"])
                    post(path + "/pause", paused=False, expected_revision=stopped["revision"])

        for item in get(f"/runs/{run}/incidents")["items"]:
            if item["state"] == "resolved":
                incident = get(f"/runs/{run}/incidents/" + item["id"])
                check = incident["checks"][-1]
                if check["status"] == "pass":
                    m = check["metrics"]
                    stories["repair"] = dict(id=item["id"], before=m["old"]["mae"], after=m["new"]["mae"])
                    break
        if set(stories) != {"run", "retail", "saas", "repair"}:
            raise RuntimeError(f"Incomplete demonstration: {list(stories)}")
        for c in get(board)["connections"]:
            if c["grants"] or c["pending"] or any(g["active"] for g in c["goals"]):
                raise RuntimeError("Unexpected outstanding permissions")
            samples = get("/business/connections/" + c["id"] + "/snapshot")["items"]
            stories[c["alias"]]["target"] = c["goals"][0]["target"]
            stories[c["alias"]]["samples"] = [
                dict(id=x["id"], created=x["created"], kind=x["kind"],
                     reading=dict(metrics=x["reading"]["metrics"], sku=x["reading"].get("sku")))
                for x in samples
            ]
        return stories


if __name__ == "__main__":
    os.environ.update(APP_ENV="local", ORIGIN="http://localhost:3000",
                      SESSION_SECRET=secrets.token_urlsafe(48), PLANNER_MODE="rules",
                      NEXORA_BUSINESS_V2="1")
    from backend import db
    from benchmarks.run import prepare
    from enterprise_sandbox.seed import load

    e = db.engine()
    result = record(e, prepare(load(e), 42))
    e.dispose()
    print("Recorded synthetic workflows and recovery", list(result))
    (db.ROOT / "data/showcase.json").write_text(json.dumps(result), encoding="utf8")
