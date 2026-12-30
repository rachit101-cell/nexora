"""Run with python -m scripts.reset_qa and a running frontend. All API writes use a temporary SQLite database."""

import os, tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from urllib.parse import urlsplit

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    os.environ.update(
        APP_ENV="local",
        SESSION_SECRET="test",
        NEXORA_BUSINESS_V2="1",
        PLANNER_MODE="rules",
        ORIGIN="http://localhost:3210",
        DATABASE_URL="sqlite:///" + str(Path(temp) / "qa.db"),
    )
    from backend import db, worker, monitor
    from backend.business import runtime
    from backend.main import create_app
    from enterprise_sandbox.seed import seed
    import shutil

    command.upgrade(Config("alembic.ini"), "head")
    e = db.engine()
    shutil.copyfile("data/artifacts/retail-42.joblib", Path(temp) / "retail-42.joblib")
    fleet = seed(e, 42, Path(temp))
    with db.tx(e, True) as d:
        orig = db.create_run(d)["id"]
    client = TestClient(
        create_app(e), headers={"X-Nexora": "1", "Origin": "http://localhost:3210"}
    )
    created = []
    errors = []

    def intercept(route):
        q = route.request
        u = urlsplit(q.url)
        if u.path.endswith("/events"):
            return
        if u.path.endswith("/ready"):
            worker.beat(e)
        resp = client.request(
            q.method,
            u.path + "?" + u.query,
            headers={
                "Content-Type": "application/json",
                "Idempotency-Key": q.headers.get("idempotency-key", ""),
            },
            content=q.post_data_buffer,
        )
        if q.method == "POST" or resp.status_code >= 400:
            print(u.path, resp.status_code, resp.text[:180], flush=True)
        if resp.status_code >= 400:
            errors.append((u.path, resp.status_code))
        if u.path.endswith("/reset") and resp.status_code == 201:
            r = resp.json()["id"]
            created.append(r)
            monitor.tick(e, fleet, r)
            runtime.poll(e, r)
        route.fulfill(
            status=resp.status_code, body=resp.content, content_type="application/json"
        )

    with sync_playwright() as w:
        b = w.chromium.launch(channel="chrome")
        p = b.new_page(
            viewport={"width": 1366, "height": 840},
            reduced_motion="reduce",
            service_workers="block",
        )
        p.route("**/api/v1/**", intercept)
        p.on("pageerror", lambda err: errors.append(str(err)))
        p.set_default_timeout(30000)

        def click(t):
            p.get_by_role("button", name=t, exact=True).click()

        p.goto("http://localhost:3210/?run=" + orig)
        click("Reset demo")
        p.locator("dialog[open]").wait_for()
        click("Cancel")
        assert not created
        for width in [1366, 360]:
            p.set_viewport_size({"width": width, "height": 840})
            click("Reset demo")
            p.locator(".demoDialog").screenshot(
                path=f"docs/evidence/reset/confirm-{width}.png"
            )
            assert p.locator(".demoDialog").evaluate("e=>e.scrollWidth<=e.clientWidth")
            before = p.url
            p.locator("dialog[open] button.primary").click()
            p.wait_for_timeout(1800)
            print(
                p.url,
                p.locator(".banner").all_inner_texts(),
                errors,
                created,
                flush=True,
            )
            p.wait_for_url(lambda u: u != before)
            p.locator(".judgeHint").wait_for()
            p.get_by_text("Explore staffing", exact=True).click()
            p.get_by_text("Save proposed goal", exact=True).wait_for()
            assert p.evaluate("innerWidth>=document.documentElement.scrollWidth")
            print(width, "fresh demo and SaaS discovery passed", flush=True)
        assert len(set(created)) == 2
        p.get_by_text("Back to saved session", exact=True).click()
        p.wait_for_url("**/?run=" + orig)
        p.get_by_role("button", name="Reset demo").wait_for()
        assert (
            p.locator(".sessionPicker option").filter(has_text="Judge demo").count()
            == 1
        )
        p.evaluate("sessionStorage.setItem('role','viewer')")
        p.reload()
        p.locator(".sessionPicker").wait_for()
        assert p.locator(".resetDemo").count() == 0
        print("cancel, return, compact selector, viewer passed", errors)
        assert not errors
        b.close()
    client.close()
    e.dispose()
