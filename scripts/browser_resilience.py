"""Read-only checks for the QA stack. No change to network settings on the host."""

import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.stdout.reconfigure(encoding="utf8")
out = Path("docs/evidence/browser-qa")
root = "http://localhost:3110"
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1440, "height": 1000})
    page = ctx.new_page()
    page.set_default_timeout(50000)
    calls = []

    def disrupt(route):
        calls.append(route.request.url)
        if len(calls) == 1:
            route.abort("failed")
        else:
            route.continue_()

    page.route("**/api/v1/session?*", disrupt)
    page.goto(root, wait_until="domcontentloaded")
    page.locator("article [role=alert]").wait_for()
    print(
        "First request interrupted",
        page.locator("article [role=alert]").inner_text(),
        flush=True,
    )
    page.wait_for_timeout(16000)
    print(
        "Session attempts after 16 seconds",
        len(calls),
        "status",
        page.locator("header .status").inner_text(),
        flush=True,
    )
    if page.locator("article [role=alert]").count():
        page.screenshot(path=str(out / "cold-start.png"))
        page.get_by_role("button", name="Refresh").click()
    page.get_by_text("Dependency map", exact=True).wait_for()
    print("Dashboard accessible after retry", len(calls), flush=True)
    run = page.get_by_label("Run", exact=True)
    ids = run.locator("option").evaluate_all("(els)=>els.map(el=>el.value)")
    print("run count", len(ids))
    run.select_option(ids[-1])
    page.wait_for_url("**/?run=" + ids[-1])
    page.get_by_text("Dependency map", exact=True).wait_for()
    expect(page.get_by_label("Run", exact=True)).to_have_value(ids[-1])
    print("PASS run selector", ids[-1], flush=True)
    page.get_by_role("link", name="Model fleet").click()
    page.get_by_text("Latest observation").first.wait_for()
    page.go_back()
    page.get_by_text("Dependency map", exact=True).wait_for()
    expect(page.get_by_label("Run", exact=True)).to_have_value(ids[-1])
    print("PASS browser history", page.url, flush=True)
    page.get_by_role("link", name="Benchmarks").click()
    page.get_by_text("Download trial CSV").wait_for()
    print(
        "Benchmark selector count",
        page.locator("article select").count(),
        "report links",
        page.locator("article a").all_inner_texts(),
    )
    print(
        "API record count",
        len(ctx.request.get(root + "/api/v1/benchmarks").json()["items"]),
    )
    page.screenshot(path=str(out / "benchmark-history.png"), full_page=True)
    b.close()
