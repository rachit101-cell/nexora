"""Exercise an isolated new run through Chrome and the SDK on the native stack."""

import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

out = Path("docs/evidence/extensions")
out.mkdir(exist_ok=True, parents=True)
with sync_playwright() as play:
    browser = play.chromium.launch(channel="chrome")
    page = browser.new_page(viewport={"width": 1440, "height": 950})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def btn(label):
        return page.get_by_role("button", name=label, exact=True)

    page.goto("http://localhost:3000", wait_until="networkidle")
    if not btn("Start run").is_visible():
        btn("New run").click()
    page.get_by_label("Seed").fill("40")
    page.get_by_label("Policy").select_option("adaptive")
    initial = page.url
    btn("Start run").click()
    page.wait_for_url(lambda u: "/?run=" in u and u != initial)
    run = page.url.split("?run=")[1]
    print("Test run", run)
    issue = [sys.executable, "-m", "sdk.issue", run]
    try:
        page.get_by_text("Dependency map", exact=True).wait_for()
        assert page.locator("button.node").count() == 6
        for _ in range(30):
            if page.request.get("http://localhost:3000/api/v1/runs/" + run).json()[
                "last_tick"
            ]:
                break
            time.sleep(1)
        page.screenshot(path=out / "overview.png", full_page=True)
        page.get_by_role("navigation").get_by_role("link", name="Model fleet").click()
        btn("Estimate churn").wait_for()
        assert page.locator(".fleetModels section").count() == 6
        btn("Estimate churn").click()
        page.get_by_text("Estimated churn probability").wait_for()
        btn("Check availability").click()
        page.locator(".choice.picked").filter(has_text="tick").first.wait_for()
        print("Six models, churn and support passed")
        subprocess.run(issue, check=True)
        env = dict(os.environ, NEXORA_SDK_TOKEN=Path(f"data/sdk-{run}.key").read_text())
        subprocess.run([sys.executable, "-m", "sdk.example", run], env=env, check=True)
        page.get_by_text("2 samples", exact=False).first.wait_for()
        page.get_by_text("local-orders", exact=False).wait_for()
        page.screenshot(path=out / "fleet.png", full_page=True)
        page.set_viewport_size({"width": 360, "height": 800})
        page.screenshot(path=out / "mobile.png", full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth") <= 360
        assert not errors, errors
        print("SDK integration and mobile width passed")
    finally:
        page.set_viewport_size({"width": 1440, "height": 950})
        subprocess.run(issue + ["--revoke"], check=True)
        if (
            page.get_by_label("Run", exact=True).input_value() == run
            and btn("Pause").is_visible()
        ):
            btn("Pause").click()
            btn("Resume").wait_for()
            print("Paused test run")
        browser.close()
