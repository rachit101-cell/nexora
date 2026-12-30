"""Read-only checks for charts with a connected two-domain local session."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import sys
out=Path('docs/evidence/charts')
out.mkdir(exist_ok=True,parents=True)
with sync_playwright() as w:
 b=w.chromium.launch(channel='chrome')
 p=b.new_page(viewport={'width':1366,'height':900},has_touch=True)
 p.set_default_timeout(22000)
 errors=[]
 p.on('request',lambda r: errors.append(r.method) if r.method!='GET' else None)
 p.on('pageerror',lambda e:errors.append(str(e)))
 def go(path):
  p.goto('http://localhost:3210/'+path+'?run='+sys.argv[1],wait_until='domcontentloaded')
 def button(name):
  return p.get_by_role('button',name=name,exact=True).first
 def size(width):
  p.set_viewport_size({'width':width,'height':900})
  p.wait_for_timeout(350)
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),p.url
 go('')
 panel=p.locator('.pulsePanel')
 chart=panel.locator('.historyCanvas')
 chart.wait_for()
 label=panel.locator('.historyTitle > div:first-child small')
 old=label.inner_text()
 print('First reading',old)
 p.wait_for_function('(old)=>document.querySelector(".pulsePanel .historyTitle > div:first-child small")?.textContent!==old',arg=old,timeout=45000)
 print('Next reading',label.inner_text())
 button('Last 40 checks').click()
 button('Are we on target?').click()
 assert 'readings' in panel.locator('.historyQA p').inner_text()
 panel.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
 p.wait_for_timeout(350)
 chart.press('Home')
 assert chart.get_attribute('aria-valuenow')=='1'
 chart.press('End')
 assert chart.get_attribute('aria-valuenow')==chart.get_attribute('aria-valuemax')
 chart.hover(position={'x':210,'y':100})
 panel.locator('.historyTip').wait_for()
 p.wait_for_timeout(720)
 assert panel.locator('.historyGuide small').last.evaluate("el=>el.offsetHeight<24")
 panel.screenshot(path=out/'overview.png')
 print(panel.inner_text()[:420])
 button('Bar chart').click()
 chart.locator('rect').first.wait_for()
 button('What changed?').click()
 size(360)
 chart.tap(position={'x':65,'y':60})
 panel.locator('.historyTip').wait_for()
 p.wait_for_timeout(500)
 panel.screenshot(path=out/'mobile.png')
 button('Service').click()
 p.get_by_text('Growth of the service queue',exact=True).wait_for()
 print('Service',panel.inner_text()[:200])
 p.emulate_media(reduced_motion='reduce')
 assert chart.locator('svg').evaluate("e=>getComputedStyle(e).animationName")=='none'
 size(1366)
 go('business')
 p.locator('.historyCanvas').first.wait_for()
 button('Bar chart').click()
 size(360)
 for path in ['fleet','benchmarks']:
  go(path)
  row=p.locator('.rankViz button').first
  row.wait_for()
  if path=='benchmarks':
   button('False alarms').click()
   p.get_by_text('Alerts raised in error').wait_for()
   button('Recovery').click()
  row.hover()
  print(path,p.locator('.rankViz p').first.inner_text())
  size(1366)
  p.locator('.rankViz').first.screenshot(path=out/(path+'.png'))
  size(360)
 go('present')
 p.locator('.readingBar').first.focus()
 p.locator('.barBubble').first.wait_for()
 print(p.locator('.barBubble').first.inner_text())
 print('Errors or writes',errors)
 assert not errors
 b.close()