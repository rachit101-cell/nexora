import json
import sys
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

r, f, offline = sys.argv[1:]
url = "http://localhost:3210"
out = Path("docs/evidence/v2")
with httpx.Client(
    base_url=url + "/api/v1", headers={"X-Nexora": "1"}, trust_env=False, timeout=20
) as client:
    client.get("/session").raise_for_status()

    def event(after):
        with client.stream(
            "GET", "/runs/" + r + "/events", headers={"Last-Event-ID": str(after)}
        ) as stream:
            for line in stream.iter_lines():
                if line.startswith("data: "):
                    return json.loads(line[6:])

    first = event(0)
    current = first
    seen = set()
    for _ in range(14):
        assert current["run_id"] == r and current["seq"] not in seen
        seen.add(current["seq"])
        if current["kind"] == "workflow.compensated":
            break
        current = event(current["seq"])
    assert current["kind"] == "workflow.compensated"
    print("SSE resumed without duplicate", sorted(seen))
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1440, "height": 940})
    pg.goto(url + "/business?run=" + r + "&company=saas&workflow=" + f)
    pg.get_by_role("dialog").get_by_text("compensated", exact=True).wait_for()
    pg.screenshot(path=out / "compensated.png")
    pg.goto(url + "/business?run=" + offline + "&company=saas")
    pg.get_by_role("button", name="Retry discovery").wait_for()
    assert pg.get_by_text("Process dependencies").count() == 0
    pg.screenshot(path=out / "outage.png")
    print("Outage and compensation rendered")
    b.close()
