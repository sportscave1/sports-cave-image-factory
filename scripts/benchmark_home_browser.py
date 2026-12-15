"""Time fresh and repeat browser visits to all Home panels with synthetic storage."""
from pathlib import Path
import socket
import subprocess
import sys
from urllib.request import urlopen
from time import sleep
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PROBE = """
window.homeMarks = {};
const sections = {
  toolbar: '#sports-cave-os-top-bar',
  navigation: '[data-testid="stSidebar"] button',
  planner: '#sc-home-active-planner',
  sports: '.sc-daily-summary',
  calendar: '.sc-cal-wrap',
  statuses: '.sc-brief-status',
  seo: '.sc-seo-daily',
  ads: '[data-ad-product]',
  crm: '.sc-home-crm',
  recommendations: '.sc-meta-brief',
  designs: '#fixture-design',
  weekly: '[data-testid="stMetric"]',
  team: '.sc-weekly-team tbody tr',
  completed: '.sc-weekly-completed tbody tr:nth-child(100)'
};
function checkHome(){
  for(const [name,selector] of Object.entries(sections)){
    if(!window.homeMarks[name] && document.querySelector(selector))
      window.homeMarks[name] = Math.round(performance.now());
  }
  if(Object.keys(window.homeMarks).length === Object.keys(sections).length){
    requestAnimationFrame(()=>window.homeMarks.full = Math.round(performance.now()));
  }else requestAnimationFrame(checkHome);
}
requestAnimationFrame(checkHome);
"""

def run():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    process = subprocess.Popen([sys.executable, '-m', 'streamlit', 'run',
        'tests/fixtures/home_dashboard_benchmark.py', '--server.address=127.0.0.1',
        f'--server.port={port}', '--server.headless=true', '--browser.gatherUsageStats=false',
        '--server.fileWatcherType=none'], cwd=ROOT)
    try:
        for _ in range(80):
            if process.poll() is not None:
                raise RuntimeError('Fixture failed to start')
            try:
                with urlopen(url + '/_stcore/health', timeout=1):
                    break
            except OSError:
                sleep(.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport=dict(width=1600,height=960))
            page.add_init_script(PROBE)
            page.on('pageerror', lambda e: print('Page error', e))
            for visit in ('first','repeat 1','repeat 2','repeat 3'):
                page.goto(url,wait_until='domcontentloaded')
                try:
                    page.wait_for_function('window.homeMarks.full || document.querySelector(\'[data-testid="stException"]\')',timeout=15000)
                finally:
                    marks = page.evaluate('window.homeMarks')
                    print(visit, 'ms', marks, flush=True)
                    if not marks.get('full'):
                        print(ascii(page.locator('body').inner_text()[-850:]))
                        raise RuntimeError('Incomplete dashboard')
                assert not page.locator('[data-testid="stException"]').count()
            page.get_by_text('Interactive tables',exact=True).click()
            page.wait_for_function("document.querySelectorAll('[data-testid=stDataFrame]').length === 2",timeout=10000)
            browser.close()
    finally:
        process.terminate()
        process.wait(timeout=10)

if __name__ == '__main__':
    run()
