import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.stdout.reconfigure(encoding="utf-8")
root = os.getenv("WEB", "http://localhost:3000")
out = Path("docs/evidence/redesign" if root.endswith(":3210") else "docs/evidence")
out.mkdir(exist_ok=True,parents=True)
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    c = b.new_context(viewport={"width": 1440, "height": 1000})
    page = c.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console", lambda m: print(m.type, m.text[:140]) if m.type == "error" else None
    )
    page.on("dialog", lambda d: d.accept())
    page.goto(root, wait_until="domcontentloaded")
    page.get_by_role("button", name="New run", exact=True).wait_for(timeout=60000)
    print(page.locator("body").inner_text()[:500], flush=True)
    if not page.get_by_text("Start run", exact=True).is_visible():
        page.get_by_text("New run", exact=True).click()
    old = page.url
    page.get_by_text("Start run", exact=True).click()
    page.wait_for_url(lambda u: "/?run=" in u and u != old, timeout=60000)
    url = page.url
    page.get_by_text("Dependency map").wait_for()
    page.get_by_role("link", name="Inject fault", exact=True).click()
    page.get_by_text("Queue fault").click()
    page.get_by_text("Queued ·", exact=False).wait_for()
    page.get_by_text("Shadow comparison").wait_for(timeout=50000)
    print("detected", page.url, flush=True)
    c.set_offline(True)
    page.get_by_text("Disconnected", exact=True).wait_for(timeout=18000)
    c.set_offline(False)
    page.get_by_text("Live", exact=True).wait_for(timeout=20000)
    page.get_by_text("Independent verification").wait_for(timeout=50000)
    page.goto(url)
    page.get_by_text("Independent verification").wait_for()
    page.screenshot(path=str(out / "desktop.png"), full_page=True)
    print(page.locator("body").inner_text(), flush=True)
    page.reload()
    page.get_by_text("Agent timeline").wait_for()
    logs = page.locator(".log").all_inner_texts()
    assert len(set(logs)) == len(logs) > 3
    page.set_viewport_size({"width": 360, "height": 800})
    page.screenshot(path=str(out / "mobile.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    if page.get_by_text("Pause", exact=True).is_visible():
        page.get_by_text("Pause", exact=True).click()
    page.get_by_text("Paused", exact=True).wait_for()
    page.get_by_label("Local role").select_option("viewer")
    page.get_by_text("Dependency map").wait_for()
    expect(page.get_by_text("New run", exact=True)).to_have_count(0)
    print("page errors", errors)
    assert not errors
    b.close()
