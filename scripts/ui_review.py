import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
stage=sys.argv[1]
run=sys.argv[2]
out=Path("docs/evidence/redesign")/stage
out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
 browser=pw.chromium.launch(channel="chrome",headless=True)
 p=browser.new_page(reduced_motion='reduce')
 p.set_default_timeout(60000)
 errors=[]
 p.on('response',lambda r:errors.append((r.status,r.url.split('?')[0])) if r.status>=400 else None)
 p.on('pageerror',lambda e:errors.append(str(e)))
 p.on('console',lambda e:errors.append(e.text[:130]) if e.type=='error' else None)
 for path,needle in zip(['','fleet','incidents','business','memory','lab','benchmarks','governance']+(['present'] if stage!='before' else []),['Dependency map','Latest observation','Incident history','Workflow history','Verified history','Queue fault','Paired trials','Frozen thresholds','Exit presentation']):
  p.goto("http://localhost:3210/"+path+"?run="+run,wait_until="domcontentloaded")
  p.get_by_text(needle,exact=False).first.wait_for()
  if stage!='before' and path in ('','present'):p.locator('.resultStory').first.wait_for()
  if stage!='before' and path=='governance':p.get_by_text('Business permissions',exact=False).first.wait_for()
  if stage!='before' and path=='memory':p.locator('.flowRow').first.wait_for()
  if stage!='before' and path=='benchmarks':p.get_by_text("Download trial CSV").wait_for()
  if stage!='before' and path=='present':p.locator('.sessionPicker option[value=browse]').wait_for(state='attached')
  for w,h in [(1440,900),(1366,768),(768,1024),(360,800)]:
   p.set_viewport_size({'width':w,'height':h})
   p.evaluate('window.scrollTo(0,0)')
   p.wait_for_timeout(280)
   overflow=p.evaluate('document.documentElement.scrollWidth-innerWidth')
   if overflow:errors.append((path,w,overflow))
   p.screenshot(path=out/f"{path or 'overview'}-{w}.png",full_page=True)
  print(path or 'overview',errors,flush=True)
 browser.close()
 assert not errors,errors