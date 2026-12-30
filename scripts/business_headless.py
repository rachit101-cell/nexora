"""No browser. Only the isolated 3210 demo. Authorize one synthetic goal."""

import time
import uuid

import httpx

url = "http://localhost:3210"
with httpx.Client(
    base_url=url + "/api/v1",
    headers={"X-Nexora": "1", "Origin": url},
    trust_env=False,
    timeout=25,
) as c:

    def post(path, **body):
        return (
            c.post(path, json=body, headers={"Idempotency-Key": uuid.uuid4().hex})
            .raise_for_status()
            .json()
        )

    def wait(path, condition):
        for _ in range(80):
            response = c.get(path).raise_for_status().json()
            if condition(response):
                return response
            time.sleep(1)
        raise RuntimeError("Expected state missing")

    c.get("/session").raise_for_status()
    assert c.get("/features").json()["business"]
    run = post("/runs", seed=44, mode="adaptive")
    r = run["id"]
    print("New isolated run", r)
    path = "/business"
    conn = post(path + "/connections", run_id=r, alias="saas")
    cid = conn["id"]
    post(path + "/connections/" + cid + "/discover", expected_revision=1)
    board = wait(
        path + "?run_id=" + r, lambda x: x["connections"][0]["status"] == "ready"
    )
    g = post(
        path + "/goals",
        connection_id=cid,
        metric="backlog_growth",
        direction="at_most",
        target=0,
        priority=1,
    )
    post(
        path + "/goals/" + g["id"] + "/activate",
        mode="adaptive",
        policy_version=board["policy"],
        expected_revision=g["revision"],
    )
    rows = wait(
        path + "/workflows?run_id=" + r,
        lambda x: x["items"] and x["items"][0]["state"] == "verified",
    )
    f = c.get(path + "/workflows/" + rows["items"][0]["id"]).json()
    op = f["operations"][0]
    assert op["passed"] and len(op["evidence"]) == 2 and len(f["operations"]) == 1
    print(
        "Verified",
        f["id"],
        f["plan"]["before"],
        op["receipt"]["metrics"],
        op["evidence"],
    )
    post("/runs/" + r + "/pause", paused=True, expected_revision=run["revision"])
