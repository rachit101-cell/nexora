from playwright.sync_api import sync_playwright
from pathlib import Path
import sys,json,re
run,rollback=sys.argv[1:]
out=Path("docs/evidence/owner")
out.mkdir(exist_ok=True,parents=True)
with sync_playwright() as pw:
 b=pw.chromium.launch(channel="chrome")
 p=b.new_page(viewport={"width":1366,"height":820},reduced_motion='reduce')
 p.set_default_timeout(14000)
 errors=[]
 p.on('pageerror',lambda e:errors.append(str(e)))
 p.on('request',lambda r:errors.append(r.method) if r.method!='GET' else None)
 def go(path,r=run):
  p.goto('http://localhost:3210/'+path+'?run='+r,wait_until="domcontentloaded")
  p.locator('.sessionPicker option[value=browse]').wait_for(state="attached")
  p.wait_for_timeout(800)
 def check():
  assert not p.locator('pre').count()
  assert not re.search(r'\b[a-f0-9]{16,}\b',p.locator('body').inner_text())
  for w in [360,1366]:
   p.set_viewport_size({"width":w,"height":820})
   p.wait_for_timeout(180)
   if p.evaluate('document.documentElement.scrollWidth>innerWidth'):errors.append((p.url,w))
 go('')
 picker=p.locator('.sessionPicker select')
 print(picker.locator('option').all_text_contents())
 picker.select_option('browse')
 p.wait_for_timeout(1600)
 print(p.locator('dialog').inner_text())
 p.screenshot(path=out/'sessions.png')
 p.locator('.sessionLine').first.get_by_text('Rename').click()
 p.locator('dialog form input').fill('Weekend stock check')
 p.locator('dialog form button.primary').click()
 p.locator('dialog input[type=search]').fill('Weekend')
 assert p.locator('.sessionLine').count()==1
 go('')
 assert 'Weekend stock check' in picker.inner_text()
 for path in ['','fleet','incidents','business','memory','lab','benchmarks','governance']:
  go(path)
  print(path,p.locator('h1').first.inner_text())
  check()
 go('business',run+'&company=retail')
 p.locator('button').filter(has_text='Both independent checks gave the same result').first.click()
 p.locator('.businessDrawer .ownerFacts').wait_for()
 assert 'Independent check 2' in p.locator('.businessDrawer').inner_text()
 check()
 for r in [run,rollback]:
  go('present',r)
  p.get_by_text('What changed and how we checked it',exact=True).first.click()
  facts=p.locator('.ownerFacts').first
  print(facts.inner_text())
  assert 'Independent check 2' in facts.inner_text()
  assert ('The checks confirmed the goal was met.' if r==run else 'The original goal was missed.') in facts.inner_text()
  with p.expect_download() as d:facts.locator('button').click()
  assert json.loads(d.value.path().read_text())['operations']
  check()
  for w in [1366,360]:
   p.set_viewport_size({"width":w,"height":820})
   facts.scroll_into_view_if_needed()
   p.screenshot(path=out/(('restored' if r==rollback else 'verified')+str(w)+'.png'))
  p.set_viewport_size({"width":1366,"height":820})
 print('errors',errors)
 assert not errors
 b.close()