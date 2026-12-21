from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import seo_navigation as nav

FIXTURE=Path(__file__).parent/'fixtures'/'seo_phase1_preview.py'

class Phase1UITests(unittest.TestCase):
    def setUp(self):
        # AppTest does not serialize stateful expanders; emulate the browser's
        # bool widget state so child button reruns keep their section open.
        from streamlit.testing.v1 import element_tree
        from streamlit.proto.WidgetStates_pb2 import WidgetState
        original = element_tree.ElementTree.get_widget_states
        def states(tree):
            result = original(tree)
            for node in tree.expander:
                if node.proto.id:
                    result.widgets.append(WidgetState(id=node.proto.id, bool_value=bool(node.proto.expanded)))
            return result
        self.expanders = patch.object(element_tree.ElementTree, 'get_widget_states', states)
        self.expanders.start()
        self.temp=tempfile.TemporaryDirectory()
        self.env=patch.dict('os.environ',{'SEO_PHASE1_FIXTURE_DIR':self.temp.name,'SEO_PHASE1_MODE':'local'})
        self.env.start()
        self.network=patch('requests.sessions.Session.request',side_effect=AssertionError('External requests forbidden in offline UI'))
        self.database=patch('psycopg.connect',side_effect=AssertionError('Production persistence forbidden in offline UI'))
        self.network_mock=self.network.start(); self.database_mock=self.database.start()
    def tearDown(self):
        self.assertEqual(self.network_mock.call_count,0)
        self.assertEqual(self.database_mock.call_count,0)
        self.expanders.stop()
        self.network.stop(); self.database.stop()
        self.env.stop(); self.temp.cleanup()
    def app(self):return AppTest.from_file(str(FIXTURE),default_timeout=15).run()
    def select(self,app,label,value):
        next(x for x in app.selectbox if x.label==label).set_value(value).run()
        self.assertEqual(list(app.exception),[])
    def click(self,app,label):
        next(x for x in app.button if x.label==label).click().run()
        self.assertEqual(list(app.exception),[])
    def test_analytics_plan_review_history_flow(self):
        app=self.app(); self.assertEqual(list(app.exception),[])
        self.select(app,'Workspace',nav.SEO_ANALYTICS_ROUTE)
        self.select(app,'View','Queries')
        next(x for x in app.expander if x.label=='Details and Plan task').proto.expanded = True
        app.run()
        self.click(app,'Create Plan task')
        self.select(app,'Workspace',nav.SEO_PLAN_ROUTE)
        self.assertTrue(any('title' in d.value and any('Review search performance' in title for title in d.value['title']) for d in app.dataframe))
        self.click(app,'Prepare linked content draft')
        self.select(app,'Workspace',nav.SEO_REVIEW_ROUTE)
        self.click(app,'Save review decision')
        self.select(app,'Workspace',nav.SEO_HISTORY_ROUTE)
        self.assertTrue(any('Review decision' in x.label for x in app.expander))
        self.select(app,'Workspace',nav.SEO_RESEARCH_ROUTE)
        self.click(app,'Evaluate loaded search opportunities')
        self.assertTrue(any('Scan completed' in x.value for x in app.success))
    def test_all_views_and_partial_failure_keep_working_source(self):
        app=self.app(); self.select(app,'Workspace',nav.SEO_ANALYTICS_ROUTE)
        for view in ('Queries','Pages','Channels','Engagement','Ecommerce','Events','Audience','Realtime','Overview details','Store operations','Mappings'):
            self.select(app,'View',view)
        self.select(app,'View','Pages')
        app.session_state['fixture-fail-ga4']=True
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any('GA4 is unavailable' in x.value for x in app.warning))
        self.assertTrue(any('Google organic clicks'==m.label and m.value=='4.00' for m in app.metric))
    def test_closed_conversion_panel_skips_landing_page_report(self):
        app = self.app()
        self.select(app, 'Workspace', nav.SEO_ANALYTICS_ROUTE)
        self.assertTrue(any(x.label == 'Landing-page conversion context (GA4)' for x in app.expander))
        self.assertNotIn(('landingPagePlusQueryString',), app.session_state['fixture-ga4-dimensions'])

    def test_existing_blog_project_editor_offline(self):
        app=self.app(); self.select(app,'Workspace',nav.SEO_REVIEW_ROUTE)
        self.select(app,'Content workflow','Blog projects')
        self.click(app,'+ New')
        self.assertFalse(app.exception)
        self.assertTrue(any(x.label=='Project' for x in app.selectbox))

    def test_saved_search_link_seeds_the_consolidated_filter(self):
        app=self.app()
        app.query_params['global_search']='sports art'
        self.select(app,'Workspace',nav.SEO_ANALYTICS_ROUTE)
        self.assertEqual(next(x for x in app.text_input if x.label=='Filter rows').value,'sports art')
        app.run()
        self.assertFalse(app.exception)

    def test_opening_plan_closes_analytics_before_reusing_mapping_editor(self):
        app = self.app()
        self.select(app, 'Workspace', nav.SEO_ANALYTICS_ROUTE)
        self.select(app, 'View', 'Mappings')
        self.select(app, 'Workspace', nav.SEO_PLAN_ROUTE)
        self.assertFalse(app.exception)
        self.assertFalse(any(x.label == 'View' for x in app.selectbox))
        self.select(app, 'Tool', 'Keyword mappings')
        self.assertFalse(app.exception)

    def test_lightweight_home_and_section_filters(self):
        with patch('seo_workspace.LocalSEOStore.load', side_effect=AssertionError('Unexpected workspace read')):
            app = self.app()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state['fixture-ga4-dimensions'], [()])
            self.select(app, 'Market', 'United States')
            self.select(app, 'Page', 'Darts collection')
            self.select(app, 'Period', 7)
            for route in nav.SEO_MENU_ROUTES:
                if route != nav.SEO_LINKS_ROUTE:
                    self.select(app, 'Workspace', route)
            self.select(app, 'Workspace', nav.SEO_OVERVIEW_ROUTE)
            self.assertEqual(app.selectbox(key='seo-filter-page').value, 'Darts collection')
            self.assertEqual(app.selectbox(key='seo-filter-period').value, 7)
            self.assertEqual(app.selectbox(key='seo-filter-market').value, 'United States')
        self.select(app, 'Workspace', nav.SEO_LINKS_ROUTE)
        self.assertEqual([m.label for m in app.metric], ['Qualified prospects', 'Draft pitches', 'Live backlinks'])

    def test_daily_query_and_all_searches_can_be_switched(self):
        from seo_overview import COLLECTIONS
        saved = {'opportunities': [{'market': 'AU', 'query': 'cricket posters',
                                    'url': COLLECTIONS['Cricket collection']}]}
        with patch('seo_daily_ui.edition', return_value=saved):
            app = self.app()
            self.assertFalse(app.exception)
            self.assertTrue(any('cricket posters' in item.proto.body for item in app.html))
            self.select(app, 'Page', 'Cricket collection · All searches')
            self.assertTrue(any('clicks for all searches' in item.proto.body for item in app.html))
            self.select(app, 'Market', 'United Kingdom')
            self.assertEqual(app.selectbox(key='seo-filter-page').value, 'Cricket collection')
            self.select(app, 'Market', 'Australia')
            self.assertTrue(any('cricket posters' in item.proto.body for item in app.html))

if __name__=='__main__':unittest.main()
