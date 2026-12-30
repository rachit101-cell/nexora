"""Chrome acceptance run for an isolated QA instance on loopback port 3110."""

import csv
import json
import re
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.stdout.reconfigure(encoding="utf8")
root = "http://localhost:3110"
owner = subprocess.check_output(
    ["docker", "ps", "--filter", "publish=3110", "--format", "{{.Names}}"], text=True
).strip()
if owner != "nexora-qa-frontend-1":
    raise RuntimeError("Run the isolated nexora-qa Compose stack before this test.")
folder = Path("docs/evidence/browser-qa") / time.strftime("%H%M%S")
folder.mkdir(parents=True)
print(folder, flush=True)
errors = []
results = []
fault_requests = []


def log(*s):
    print(*s, flush=True)


def check(name, cond, info=""):
    results.append([name, bool(cond), info])
    log("PASS" if cond else "FAIL", name, info)


def show(name):
    page.screenshot(path=str(folder / (name + ".png")), full_page=True, timeout=60000)


def txt(s):
    return page.get_by_text(s, exact=True).first


def button(s):
    return page.get_by_role("button", name=s, exact=True)


def go(s, marker):
    if button("Open navigation").is_visible():
        button("Open navigation").click()
    page.get_by_role("navigation").get_by_role("link", name=s, exact=True).click()
    page.get_by_text(marker, exact=False).first.wait_for()
    check(
        "navigation " + s,
        page.get_by_role("heading", name=s, exact=True).first.is_visible()
        and run in page.url,
    )


def role(name):
    with page.expect_navigation(wait_until="domcontentloaded"):
        page.get_by_label("Local role").select_option(name)
    expect(page.get_by_label("Local role")).to_have_value(name, timeout=30000)


def read(path):
    res = ctx.request.get(root + "/api/v1/" + path, timeout=60000)
    assert res.ok, (path, res.status)
    return res.json()


def endpoint():
    return "runs/" + run


def create(seed=40, mode="adaptive", review=False):
    global run
    if not button("Start run").is_visible():
        button("New run").click()
    page.get_by_label("Seed").fill(str(seed))
    page.get_by_label("Policy").select_option(mode)
    if review:
        page.get_by_label("Require review").check()
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/runs")
    ) as response:
        button("Start run").click()
    res = response.value
    assert res.status == 201, res.status
    page.wait_for_url(
        lambda url: "/?run=" in url and url.split("?run=")[1] != run, timeout=60000
    )
    run = page.url.split("?run=")[1]
    page.wait_for_url("**/?run=" + run)
    txt("Dependency map").wait_for()
    check(
        "create " + mode + (" reviewed" if review else ""),
        page.get_by_label("Run", exact=True).input_value() == run,
        run,
    )


def pause():
    if button("Pause").count():
        button("Pause").click()
    txt("Paused").wait_for()
    check("pause", read(endpoint())["status"] == "paused")


def fault(kind="forecast_bias", cancel=False):
    go("Fault lab", "Test the active forecast")
    page.get_by_label("Fault", exact=True).select_option(kind)
    if cancel:
        previous = len(fault_requests)
        page.once("dialog", lambda dialog: dialog.dismiss())
        button("Queue fault").click()
        check(
            "cancel confirmation",
            previous == len(fault_requests),
        )
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/faults")
    ) as response:
        button("Queue fault").click()
    page.get_by_text("Queued ·").wait_for()
    check(
        "queue " + kind,
        response.value.status == 202 and run in page.locator("article").inner_text(),
    )


def incident():
    data = read(endpoint() + "/incidents")["items"]
    return read(endpoint() + "/incidents/" + data[0]["id"])


def terminal():
    page.locator("section .row > b").filter(
        has_text=re.compile("^(resolved|escalated)$")
    ).first.wait_for(timeout=120000)
    i = incident()
    (folder / (i["id"] + ".json")).write_text(json.dumps(i, indent=2), encoding="utf8")
    log(
        "RESULT",
        i["state"],
        i["symptom"],
        [
            (d["selected"], [(x["strategy"], x.get("trials")) for x in d["candidates"]])
            for d in i["decisions"]
        ],
        [(x["status"], x["metrics"]["restore"]) for x in i["checks"]],
    )
    return i


def basic():
    global run
    check(
        "initial view",
        txt("Start a retailer run").is_visible() or button("New run").is_visible(),
    )
    create()
    txt("No incidents detected").wait_for()
    check("empty incident panel", True)
    fault(cancel=True)
    page.get_by_text("Shadow comparison").wait_for(timeout=90000)
    show("detected")
    ctx.set_offline(True)
    try:
        txt("Disconnected").wait_for(timeout=30000)
        check("offline preserves evidence", txt("Shadow comparison").is_visible())
    finally:
        ctx.set_offline(False)
    txt("Live").wait_for(timeout=60000)
    i = terminal()
    check(
        "reconnected and verified",
        i["state"] == "resolved"
        and all(x["status"] == "pass" for x in i["checks"])
        and len(i["checks"]) >= 1,
        i["id"],
    )
    check("lineage", i["evidence"]["affected"] == ["demand", "inventory", "recommend","support"])
    check("three choices", len(i["decisions"][0]["candidates"]) == 3)
    go("Overview", "Dependency map")
    txt("Independent verification").wait_for()
    for label in ["Inventory", "Recommendations", "Fraud scoring", "Demand forecast"]:
        node = page.locator("button.node").filter(has_text=label)
        node.focus()
        page.keyboard.press("Enter")
        page.get_by_text(label + " · recent observations", exact=True).click()
        check(
            "keyboard " + label,
            label in page.locator(".map summary").inner_text()
            and page.locator(".map pre").is_visible(),
        )
        page.locator(".map summary").click()
    show("overview")
    page.get_by_role("link", name="Full evidence").click()
    txt("Observations, checkpoints and decisions").click()
    check(
        "incident deep link",
        i["id"] in page.url
        and i["actions"][0]["checkpoint_id"] in page.locator("pre").inner_text(),
    )
    page.reload()
    txt("Agent timeline").wait_for()
    logs = page.locator(".log").all_inner_texts()
    check(
        "reload timeline", len(logs) == len(set(logs)) == len(i["timeline"]), len(logs)
    )
    pause()
    go("Model fleet", "Latest observation")
    check("fleet", page.locator(".fleetModels section").count() == 6)
    go("Memory", "Verified history")
    txt("Outcome ledger").click()
    check(
        "persisted outcome",
        i["actions"][0]["id"] in page.locator("details[open] pre").inner_text(),
    )
    go("Governance", "Frozen thresholds")
    txt("Frozen thresholds").click()
    check("policy", "switch_version" in page.locator("pre").inner_text())
    button("Resume").click()
    txt("Live").wait_for()
    check("resume", read(endpoint())["status"] == "live")
    pause()
    role("viewer")
    txt("Frozen thresholds").wait_for()
    check("viewer controls", button("New run").count() == button("Resume").count() == 0)
    res = ctx.request.post(
        root + "/api/v1/runs",
        data={"mode": "fixed", "seed": 42},
        headers={"Origin": root, "X-Nexora": "1", "Idempotency-Key": uuid.uuid4().hex},
    )
    check(
        "viewer API denial",
        res.status == 403 and res.json()["error"]["message"] == "Role denied",
        res.status,
    )
    role("operator")
    button("New run").wait_for()


def review(verdict):
    create(review=True)
    fault()
    page.get_by_text("awaiting review", exact=True).first.wait_for(timeout=90000)
    go("Governance", "pending")
    check("operator cannot approve", button("approve").count() == 0)
    role("reviewer")
    button(verdict).wait_for()
    show(verdict)
    with page.expect_response(
        lambda r: r.request.method == "POST" and "/approvals/" in r.url
    ) as response:
        button(verdict).click()
    check("review " + verdict, response.value.status == 200)
    go("Incidents", "Agent timeline")
    i = terminal()
    if verdict == "approve":
        check("review led to execution", bool(i["checks"]) and i["state"] == "resolved")
        check(
            "memory prior",
            any(x.get("trials", 0) > 0 for x in i["decisions"][0]["candidates"]),
        )
    else:
        check(
            "rejection prevented execution",
            i["state"] == "escalated"
            and not i["checks"]
            and i["actions"][0]["status"] == "rejected",
        )
    role("operator")
    button("Pause").wait_for()
    pause()


def alternative(kind):
    create(seed=42, mode="observe" if kind == "benign_shift" else "fixed")
    fault(kind)
    if kind == "benign_shift":
        until = time.monotonic() + 120
        warning = False
        while time.monotonic() < until:
            obs = read(endpoint() + "/observations?model_id=demand")["items"]
            if any(x["metrics"].get("shift", {}).get("warning") for x in obs):
                warning = True
                break
            page.wait_for_timeout(3500)
        check(
            "drift warning without repair",
            warning and not read(endpoint() + "/incidents")["items"],
        )
    else:
        i = terminal()
        check(
            kind + " schema/latency and downstream block",
            i["symptom"] == ("schema" if kind == "malformed" else kind)
            and next(x for x in i["observations"] if x["model_id"] == "inventory")[
                "metrics"
            ]["error"]
            == "blocked",
        )
        check(
            kind + " safe terminal",
            (
                i["state"] == "resolved"
                and len(i["checks"]) >= 2
                and all(x["status"] == "pass" for x in i["checks"])
            )
            or (
                i["state"] == "escalated"
                and (
                    not i["actions"]
                    or i["actions"][0]["status"] in ("restored", "unsafe")
                )
            ),
        )
    pause()


def mobile():
    page.set_viewport_size({"width": 360, "height": 800})
    for v, m in [
        ("Overview", "Dependency map"),
        ("Model fleet", "Latest observation"),
        ("Incidents", "Incident history"),
        ("Memory", "Verified history"),
        ("Fault lab", "Test the active forecast"),
        ("Governance", "Frozen thresholds"),
        ("Benchmarks", "Download trial CSV"),
    ]:
        go(v, m)
        width = page.evaluate("document.documentElement.scrollWidth")
        check("360px " + v, width <= 360, width)
        show("mobile-" + v)
    page.set_viewport_size({"width": 1440, "height": 1000})


def benchmarks():
    go("Benchmarks", "Download trial CSV")

    def download(target):
        with page.expect_download(timeout=60000) as dl:
            txt("Download trial CSV").click()
        dl.value.save_as(folder / target)
        with (folder / target).open() as f:
            return list(csv.DictReader(f))

    report = read("benchmarks")["items"][0]
    expected = sum(arm["n"] for arm in report["summary"].values())
    data = download("previous.csv")
    check(
        "CSV matches current report",
        len(data) == expected,
        dict(report=report["id"], expected=expected, actual=len(data)),
    )
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/benchmarks")
    ) as res:
        button("Run smoke comparison").click()
    job = res.value.json()["id"]
    check("benchmark queued", res.value.status == 202, job)
    page.get_by_text("complete · " + job[:7], exact=True).wait_for(timeout=240000)
    data = download("smoke.csv")
    check(
        "paired export",
        len(data) == 90
        and set(x["mode"] for x in data) == {"observe", "fixed", "adaptive"},
        len(data),
    )
    show("benchmarks")


def watch(response):
    if response.status >= 400:
        log("HTTP", response.status, response.url)


def start():
    global page, ctx, run
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = ctx.new_page()
    page.set_default_timeout(35000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console", lambda m: log("console", m.text[:120]) if m.type == "error" else None
    )
    page.on("response", watch)
    page.on(
        "request",
        lambda req: (
            fault_requests.append(req.url)
            if req.method == "POST" and req.url.endswith("/faults")
            else None
        ),
    )
    page.goto(root, wait_until="domcontentloaded", timeout=60000)
    page.get_by_role("button", name="New run").wait_for(timeout=60000)
    page.locator("header .status").filter(has_text=re.compile("Live|Paused")).wait_for(
        timeout=60000
    )
    run = page.get_by_label("Run", exact=True).input_value()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    log("Chrome", browser.version)
    start()
    scenarios = {
        "basic": basic,
        "approve": lambda: review("approve"),
        "reject": lambda: review("reject"),
        "malformed": lambda: alternative("malformed"),
        "timeout": lambda: alternative("timeout"),
        "mobile": mobile,
        "shift": lambda: alternative("benign_shift"),
        "benchmarks": benchmarks,
    }
    for name in sys.argv[1:] or scenarios:
        log("START", name)
        try:
            scenarios[name]()
        except Exception as exc:
            check(name, False, str(exc)[:300])
            traceback.print_exc()
            try:
                show("failure-" + name)
                if button("Pause").is_visible():
                    pause()
                ctx.close()
            except Exception:
                pass
            start()
        (folder / "checks.json").write_text(json.dumps(results, indent=2))
    check("no uncaught JS errors", not errors, errors)
    (folder / "checks.json").write_text(json.dumps(results, indent=2))
    browser.close()
    log("SUMMARY", sum(bool(r[1]) for r in results), "/", len(results))
    sys.exit(int(not all(r[1] for r in results)))
