"""Run only against the disposable v2 Compose deployment on loopback."""

import sys
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

url = "http://localhost:3210"
out = Path("docs/evidence/v2")
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(
        viewport={"width": 1440, "height": 970}, reduced_motion="reduce"
    )
    page.set_default_timeout(45000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda dialog: dialog.accept())

    def get(path):
        res = page.request.get(url + "/api/v1" + path)
        assert res.ok, (path, res.status)
        return res.json()

    def btn(name):
        return page.get_by_role("button", name=name, exact=True)

    def text(name):
        return page.get_by_text(name, exact=True).first

    def capture(name):
        page.evaluate("scrollTo(0,0)")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=out / (name + ".png"), full_page=True)
        print(name, "passed")

    def post(path, body):
        return page.request.post(
            url + "/api/v1/business" + path,
            data=body,
            headers={
                "origin": url,
                "x-nexora": "1",
                "Idempotency-Key": uuid.uuid4().hex,
            },
        )

    page.goto(url, wait_until="domcontentloaded")
    page.get_by_role("link", name="Business", exact=True).wait_for()
    if len(sys.argv) > 1:
        run = sys.argv[1]
        page.goto(url + "/business?run=" + run)
        text("Workflow history").wait_for()
    else:
        if not btn("Start run").is_visible():
            btn("New run").click()
        page.get_by_label("Seed").fill("42")
        old = page.url
        btn("Start run").click()
        page.wait_for_url(lambda u: "/?run=" in u and u != old)
        text("Dependency map").wait_for()
        run = page.get_by_label("Run", exact=True).input_value()
        print("Run", run)
        page.get_by_role("link", name="Business", exact=True).click()
        for alias in ("saas", "retail"):
            page.locator(".companies a").nth(int(alias == "saas")).click()
            btn("Connect read only").click()
            btn("Discover resources").click()
            btn("Save proposed goal").wait_for()
            btn("Save proposed goal").click()
            btn("Preview workflow").click()
            text("Workflow evidence").wait_for()
            btn("Close evidence").click()
            page.get_by_label("Automation mode").select_option("adaptive")
            btn("Activate goal").click()
            page.get_by_text("Active · target", exact=False).first.wait_for()
            goals = get("/business?run_id=" + run)["connections"]
            c = next(x for x in goals if x["alias"] == alias)
            g = c["goals"][0]
            assert (
                post(
                    "/goals/" + g["id"] + "/activate",
                    dict(
                        mode="adaptive",
                        expected_revision=g["revision"],
                        policy_version="wrong",
                    ),
                ).status
                == 403
            )
            if alias == "saas":
                page.context.set_offline(True)
                text("Disconnected").wait_for()
                page.context.set_offline(False)
                text("Live").wait_for()
            row = page.locator(".flowRow").filter(has_text="verified").first
            row.wait_for(timeout=145000)
            capture(alias)
            row.click()
            text("Workflow evidence").wait_for()
            page.reload()
            text("Workflow evidence").wait_for()
            assert "workflow=" in page.url
            page.set_viewport_size({"width": 360, "height": 800})
            capture(alias + "-drawer")
            page.keyboard.press("Escape")
            page.get_by_role("dialog").wait_for(state="hidden")
            btn("Pause automation").click()
            page.get_by_text("Automation paused", exact=False).first.wait_for()
            capture(alias + "-mobile")
            btn("Resume automation").click()
            btn("Pause automation").wait_for()
            btn("Pause automation").click()
            btn("Resume automation").wait_for()
            page.set_viewport_size({"width": 1440, "height": 970})
    with page.expect_navigation(wait_until="domcontentloaded"):
        page.get_by_label("Local role").select_option("viewer")
    text("Workflow history").wait_for()
    assert btn("Activate goal").count() == 0
    assert post("/connections", dict(run_id=run, alias="saas")).status == 403
    page.get_by_role("link", name="Overview", exact=True).click()
    text("Dependency map").wait_for()
    assert not errors, errors
    print("Viewer denial, reconnect, deep links and old dashboard passed")
    browser.close()
