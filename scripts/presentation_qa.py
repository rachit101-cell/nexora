"""Read-only presentation regression using retained sandbox runs as inputs."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import sys
base='http://localhost:3210'
out=Path('docs/evidence/redesign')
run,rollback=sys.argv[1:]
with sync_playwright() as pw:
 b=pw.chromium.launch(channel="chrome",headless=True)
 p=b.new_page(viewport={"width":1366,"height":768}, reduced_motion="reduce")
 p.set_default_timeout(60000)
 errors=[]
 writes=[]
 p.on('pageerror',lambda e:errors.append(str(e)))
 p.on('request',lambda r:writes.append(r.method) if r.method!='GET' else None)
 def go(path):
  p.goto(base+path,wait_until='domcontentloaded')
 def wait(text):
  p.get_by_text(text,exact=False).first.wait_for()
 def button(name):
  return p.get_by_role('button',name=name,exact=True)
 go('/?run='+run)
 p.get_by_role('link',name='Review a decision').click()
 wait('Recorded run')
 wait('Independent checks')
 assert 'workflow=' in p.url and 'company=' in p.url
 link=p.url
 assert p.locator('.proofText').bounding_box()['y']+p.locator('.proofText').bounding_box()['height']<768
 assert p.locator('.resultStory').evaluate("e=>getComputedStyle(e).animationName")=='none'
 button('Next').press('Enter')
 wait('Workflow planner')
 button('Back').press('Space')
 wait('Goal monitor')
 p.reload(wait_until='domcontentloaded')
 wait('Independent checks')
 assert p.url==link
 print('Overview, proof, keyboard, reduced motion and reload passed',flush=True)
 p.get_by_label("Decision history").select_option(label=next(x for x in p.get_by_label("Decision history").locator("option").all_text_contents() if "SaaS" in x and "verified" in x))
 p.wait_for_url("**/present?run=**&company=saas&workflow=**")
 wait('jobs per tick')
 wait('Independent checks')
 p.screenshot(path=out/'saas.png',full_page=True)
 go('/present?run='+rollback+'&company=saas')
 wait('Restored · goal missed')
 button('Restore').click()
 wait('Recovery verifier')
 assert p.locator('.readingBar').count()==3
 p.screenshot(path=out/'reversal.png',full_page=True)
 p.set_viewport_size(dict(width=360,height=800))
 assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
 p.screenshot(path=out/'reversal-phone.png',full_page=True)
 go('/present?run='+run+'&company=retail&workflow=unknown')
 wait('This decision is unavailable')
 print('SaaS, rollback, stale link passed',flush=True)
 def missing(route):
  r=route.fetch()
  data=r.json()
  data['operations'][0]['receipt']=None
  route.fulfill(response=r,json=data)
 p.route('**/business/workflows/*',missing)
 go(link[len(base):])
 wait('Unverified')
 assert p.get_by_text('Verified · goal met').count()==0
 p.unroute('**/business/workflows/*')
 def unsupported(route):
  r=route.fetch()
  data=r.json()
  data['plan']['metric']='unknown'
  route.fulfill(response=r,json=data)
 p.route('**/business/workflows/*',unsupported)
 go(link[len(base):])
 wait('Unsupported record')
 p.unroute('**/business/workflows/*')
 print('Unsupported data rejected',flush=True)
 p.route('**/api/v1/runs?compact=true',lambda route:route.fulfill(json={'items':[]}))
 go('/')
 button('Start run').wait_for()
 p.evaluate("sessionStorage.setItem('role','viewer')")
 p.reload(wait_until="domcontentloaded")
 wait('No runs yet')
 assert button('Start run').count()==0
 print('Missing receipt, simulated empty store, viewer, errors and mutations',errors,writes)
 assert not errors and not writes
 b.close()