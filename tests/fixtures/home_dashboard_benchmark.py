"""Offline dashboard benchmark. Use only in an isolated Streamlit process."""
import time
from datetime import timezone
from types import SimpleNamespace
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
shell = root / 'tests/fixtures/home_shell_preview.py'
__file__ = str(shell)
shell_source = shell.read_text(encoding='utf8').split("with st.container(key='home-ops-dashboard')")[0]
setup, navigation = shell_source.split('\nrender_sidebar()\n')
exec(compile(setup, str(shell), 'exec'))

import home_fast
import home_meta_morning_brief as meta
import home_sports_morning_brief as sports
import home_crm_reporting as crm
import home_ad_recommendations as ads
import home_seo_report
import morning_design_queue
from tests.test_brief_opportunity_upgrade import edition, ad

now = datetime(2026, 11, 18, 9, tzinfo=timezone.utc)
# A fresh test identity gets no data from previous visits on this server.
fixture_user = dict(current_os_user(), id="fixture-" + st.query_params.get("visitor", "default"))
current_os_user = lambda: dict(fixture_user)
st.session_state['sports_cave_current_user'] = current_os_user()
os_accounts.is_reporting_owner = lambda _: True
os_accounts.can_access_reporting = lambda _: True
os_accounts.can_access_page = lambda *_: True
account_local_now = lambda _: now
timezone_for_os_user = lambda _: timezone.utc
sports_sales_calendar = SimpleNamespace(sydney_date=lambda dt: dt.date())
safe_startup_print = print
TABLE_ROW_HEIGHT = 34

def read(value, delay=.15):
    time.sleep(delay)
    return value

def weekly(*args):
    rows = [dict(staff='Fixture', work=f'Task {n}', area='Design', actual_seconds=300,
                 timestamp=now.isoformat()) for n in range(100)]
    return read(dict(metrics=dict(tasks_completed=100), is_team_view=True,
                     team=[dict(staff='Fixture', role='Designer')], completed_work=rows), .5)

sports_cave_dashboard = SimpleNamespace(build_home_weekly_work_snapshot=weekly)
sports.get_app_setting = lambda *a, **k: read(dict(edition(), date=str(now.date())))
sports.archive_page = lambda *a, **k: read(([edition()] * 20, None))
morning_design_queue.list_jobs = lambda *a, **k: read([])
ads.saved_picks = lambda day: read([dict(ad(), product_id=str(n), market='CA',
                                        edition_date=str(day)) for n in range(101,106)], .3)
meta.get_app_setting = lambda *a, **k: read(dict(date=str(now.date()),report_date='2026-11-17',
    summary='Synthetic recommendations', recommendations=['Fixture'], roas=None,orders=None,actions=[]))
meta.home_design_refresh.render_html = lambda day: read('<div id="fixture-design">Saved designs</div>')
home_seo_report.latest = lambda: read({})
def crm_data(*args):
    return dict(start='2026-11-17',end='2026-11-17',checked_at='2026-11-18T00:00:00Z',
                ledger=dict(rows=[dict(channel='Google paid',mobile=1,desktop=2,other=0,total=3)],orders=3,matched=3,unmatched=0),
                roas=dict(facebook=2.0,google=3.5),coverage={},basis='Synthetic')
crm.saved = lambda *args: read(crm_data())
crm.request = lambda *args, **kwargs: dict(state='ready',data=crm_data())

functions = {'render_lightweight_dashboard_page', 'render_home_weekly_work',
             'format_dashboard_timestamp', 'render_html_section_title', '_home_duration_label'}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in functions:
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'app.py', 'exec'))
home_fast.prefetch(current_os_user(), now.date(), now, weekly)
exec(compile(navigation, str(shell), 'exec'))
render_sidebar()
render_lightweight_dashboard_page()
