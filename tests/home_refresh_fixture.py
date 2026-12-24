"""Isolated Home refresh reproduction, with no external connections."""
import sys
from time import sleep
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import streamlit as st
from datetime import date
import home_fast, os_accounts
import home_crm_ui
st.set_page_config(layout='wide')
st.session_state['sports_cave_current_user'] = {'id':'fixture'}
os_accounts.is_reporting_owner=lambda _:True
os_accounts.can_access_reporting=lambda _:True
os_accounts.can_access_page=lambda *args:True
home_fast.SNAPSHOTS.ttl=.5
home_fast.SNAPSHOTS.retry=.5
home_crm_ui.render=lambda *args: None
class FixtureUI:
    def fragment(self, **kwargs):
        return st.fragment(**dict(kwargs, run_every=3 if 'manual' in st.query_params else .3))
    def __getattr__(self, name):
        return getattr(st, name)

@st.cache_resource
def count():return {'n':0}
counter=count()
show_manual='manual' in st.query_params
def sports(today):
    counter['n']+=1
    if counter['n']==1:
        sleep(.4)
        raise TimeoutError('Synthetic first-read failure')
    if show_manual:
        # The manual form starts after four current-schema design suggestions.
        # Retain the first-read failure above; only repair the saved test data.
        from tests.test_brief_opportunity_upgrade import edition
        return dict(saved=dict(edition(), date=str(today)))
    return dict(saved={'date':str(today),'recommendations':[dict(title='Synthetic story '+str(counter['n']),recommendation='Test',links=[]) ]})
def meta(today):
    return dict(saved=dict(date=str(today),report_date=str(today),summary='Synthetic Meta',recommendations=['Saved recommendation']),refresh='')
show_ads='ads' in st.query_params
if show_ads:
    from top_bar import component_html
    from tests.test_brief_opportunity_upgrade import ad, edition
    import streamlit.components.v1 as components
    components.html(component_html(dict(appName='Sports Cave OS', uploadScope='fixture',
        staffUploadProgress=True, companionQueuesEnabled=True, currentRouteKey='dashboard',
        revision='fixture', searchIndex=[], navigationRouteLabels={}, navigationRouteKeys={})), height=0)
    def sports(today):
        return dict(saved=dict(edition(), date=str(today)), editions=[], statuses={},
                    ad_picks=[dict(ad(), product_id=str(i), market='CA', edition_date=str(today)) for i in range(101,106)])
home_fast.sports_data=sports
home_fast.sports_ads=lambda today: sports(today)['ad_picks'] if show_ads else []
home_fast.sports_history=lambda today: []
home_fast.sports_statuses=lambda day: {}
home_fast.meta_data=meta
home_fast.render_briefs(FixtureUI(),{'id':'fixture'},date(2026,11,18))
st.button('Full rerun')
