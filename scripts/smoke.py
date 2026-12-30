"""Exercise the live loopback deployment and its persisted outcome ledger."""

import os
import sys
import time
import uuid

import httpx

root = os.getenv("WEB", "http://localhost:3100")
client = httpx.Client(
    base_url=root + "/api/v1/",
    headers={"X-Nexora": "1", "Origin": root},
    timeout=60,
    trust_env=False,
)


def get(path):
    for attempt in range(3):
        try:
            return client.get(path).raise_for_status().json()
        except httpx.ReadTimeout:
            if attempt == 2:
                raise
            print("Retrying read", path, flush=True)


def post(path, **data):
    return (
        client.post(path, json=data, headers={"Idempotency-Key": uuid.uuid4().hex})
        .raise_for_status()
        .json()
    )


def await_ready():
    for _ in range(80):
        try:
            print(get("ready"), flush=True)
            return
        except httpx.HTTPError:
            time.sleep(2)
    raise RuntimeError("No worker heartbeat")


await_ready()
get("session")
prior = get("runs")["items"]
if "--after-restart" in sys.argv:
    assert prior and get("runs/" + prior[0]["id"] + "/memory")["items"]
    print("Previous outcome persisted", prior[0]["id"])
resume = "--resume" in sys.argv
run = (
    get("runs/" + sys.argv[sys.argv.index("--resume") + 1])
    if resume
    else post("runs", seed=40, mode="adaptive")
)
p = "runs/" + run["id"]
print("run", run, flush=True)
if not resume:
    print(
        post(p + "/faults", node="demand", kind="forecast_bias", ticks=12), flush=True
    )
start = time.monotonic()
last = 0
while time.monotonic() - start < 120:
    time.sleep(1)
    now = get(p)
    if now["last_tick"] != last:
        last = now["last_tick"]
        print("tick", last, round(time.monotonic() - start, 2), flush=True)
    items = get(p + "/incidents")["items"]
    if items and items[0]["closed_at"]:
        i = get(p + "/incidents/" + items[0]["id"])
        print("incident", i["id"], i["state"], i["evidence"])
        for d in i["decisions"]:
            print(
                "choice",
                d["selected"],
                [
                    (x["strategy"], x["trials"], x["score"])
                    for x in d["candidates"][:-1]
                ],
            )
            if "--after-restart" in sys.argv:
                assert sum(x["trials"] for x in d["candidates"][:-1]) > 0
        print(
            "checks",
            [
                (x["status"], x["metrics"]["old"], x["metrics"]["new"])
                for x in i["checks"]
            ],
        )
        print("history", get(p + "/memory")["stats"])
        post(p + "/pause", paused=True, expected_revision=now["revision"])
        assert i["state"] == "resolved" and i["checks"][-1]["status"] == "pass"
        break
else:
    raise RuntimeError("No terminal result")
print("ok")
