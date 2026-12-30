"""Read-only browser checks for the native NEXORA interface."""

from pathlib import Path
from playwright.sync_api import sync_playwright
from sys import argv

out = Path("docs/evidence/design")
base = "http://localhost:3000"
if "v2" in argv:
    base="http://localhost:3210"
    out=Path("docs/evidence/v2/original")
    out.mkdir(parents=True,exist_ok=True)
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(
        viewport={"width": 1440, "height": 960}, reduced_motion="reduce"
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base+("/?run="+argv[argv.index("v2")+1] if "v2" in argv else ""), wait_until="domcontentloaded")
    page.get_by_text("Dependency map", exact=True).wait_for(timeout=60000)
    run = page.get_by_label("Run", exact=True).input_value()

    if "disabled" in argv:
        assert page.request.get(base+"/api/v1/features").json()=={"business":False}
        assert page.get_by_role("link",name="Business",exact=True).count()==0
        assert page.request.get(base+"/api/v1/business?run_id="+run).status==404
        print("Feature disabled, baseline routes only")
    def check(file):
        page.evaluate("window.scrollTo(0,0)")
        page.wait_for_timeout(300)
        if page.locator(".tick").count():
            assert page.locator(".tick").last.evaluate("el=>el.offsetHeight<22")
        page.screenshot(path=out / (file + ".png"), full_page=True)
        width = page.evaluate("document.documentElement.scrollWidth")
        print(file, width)
        assert width <= page.viewport_size["width"]

    assert "?run=" + run in page.url
    check("overview")
    for selector in [
        "h1",
        ".subtitle",
        "nav a.active",
        ".status",
        ".legend",
        ".primary",
        "h2",
        ".node small",
    ]:
        ratio = page.locator(selector).first.evaluate("""el=>{
            const rgb = color=>color.match(/[0-9.]+/g).slice(0,3).map(Number)
            const luminance=color=>rgb(color).map(n=>n/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((v,n,i)=>v+n*[.2126,.7152,.0722][i],0)
            let parent=el
            while(parent.parentElement&&getComputedStyle(parent).backgroundImage==='none'&&getComputedStyle(parent).backgroundColor==='rgba(0, 0, 0, 0)')parent=parent.parentElement
            const background=getComputedStyle(parent)
            let colors=background.backgroundImage.match(/rgb[(][^)]*[)]/g)||[background.backgroundColor]
            const fg=luminance(getComputedStyle(el).color)
            return Math.min(...colors.map(c=>{let bg=luminance(c);return (Math.max(bg,fg)+.05)/(Math.min(bg,fg)+.05)}))
        }""")
        print("Contrast", selector, round(ratio, 2))
        assert ratio >= 4.5, selector
    page.get_by_role("button", name="10 ticks").click()
    slider = page.get_by_role("slider", name="Forecast error by tick")
    slider.press("Home")
    assert slider.get_attribute("aria-valuenow") == slider.get_attribute(
        "aria-valuemin"
    )
    slider.press("End")
    page.get_by_role("button", name="50 ticks").click()
    for btn in page.locator(".node").all():
        btn.press("Enter")
        assert btn.get_attribute("aria-pressed") == "true"
        page.locator(".map summary").click()
        assert page.locator(".map .ownerFacts").is_visible()
        page.locator(".map summary").click()
    page.get_by_role("button", name="Collapse sidebar").click()
    page.get_by_role("button", name="Expand sidebar").click()
    page.get_by_role("button", name="New run").click()
    page.get_by_role("button", name="Start run").wait_for()
    page.get_by_role("button", name="New run").click()
    page.get_by_role("button", name="25 ticks").click()
    page.locator(".node").first.click()
    for width in [1280, 1024, 768, 390, 360]:
        page.set_viewport_size({"width": width, "height": 844})
        check("overview-" + str(width))
    page.get_by_role("button", name="Open navigation").click()
    page.get_by_role("button", name="Close navigation").press("Escape")
    assert page.get_by_role("button", name="Open navigation").is_visible()
    if "quick" not in argv:
        for view, marker in [
            ("Model fleet", "Latest observation"),
            ("Incidents", "Incident history"),
            ("Memory", "Verified history"),
            ("Fault lab", "Queue fault"),
            ("Benchmarks", "Paired trials"),
            ("Governance", "Frozen thresholds"),
        ]:
            page.get_by_role("button", name="Open navigation").click()
            page.get_by_role("navigation").get_by_role(
                "link", name=view, exact=True
            ).click()
            page.get_by_text(marker, exact=False).first.wait_for()
            assert run in page.url
            check(view + "-mobile")
            page.set_viewport_size({"width": 1366, "height": 890})
            check(view)
            page.set_viewport_size({"width": 360, "height": 800})
        page.set_viewport_size({"width": 1440, "height": 900})
        runs = page.request.get(base + "/api/v1/runs").json()["items"]
        for r in runs:
            if r.get("graph_revision") == 1:
                page.goto(base + "/?run=" + r["id"])
                page.get_by_text("Dependency map", exact=True).wait_for()
                assert page.locator(".node").count() == 4
                check("legacy")
                break
    assert not errors, errors
    print("Passed browser checks", run)
    browser.close()
