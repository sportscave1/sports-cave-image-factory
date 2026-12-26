"""Saved Plan status parity, freshness and isolation in the synthetic boundary."""
import copy
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from scripts import benchmark_plan_sync as b
import seo_phase1_store as candidate


class PlanSyncTests(unittest.TestCase):
    def setUp(self):
        b.isolated()
        self.old = b.baseline()

    def compare(self, state, **kwargs):
        left, right = copy.deepcopy(state), copy.deepcopy(state)
        # Import timestamps/UUIDs are intentionally nondeterministic in production.
        # Populated linked fixtures avoid new records; freeze only when testing imports.
        with patch('seo_workspace.utc_now', return_value='2026-01-01T00:00:00Z'), patch('seo_workspace.uuid.uuid4', return_value='synthetic-new'):
            self.old.sync_sources(left, **kwargs)
        with patch('seo_workspace.utc_now', return_value='2026-01-01T00:00:00Z'), patch('seo_workspace.uuid.uuid4', return_value='synthetic-new'):
            candidate.sync_sources(right, **kwargs)
        self.assertEqual(left, right)
        return right

    def test_populated_statuses_and_repeated_calls(self):
        state=b.fixture(120)
        statuses=['Idea','Brief','Draft','Ready for Owner','Published','Archived','Complete','Deferred','unknown']
        for i,row in enumerate(state['blog_records']):
            row['status']=statuses[i%len(statuses)]
            row['workflow_status']='Ready for review'
        for _ in range(3):state=self.compare(state)

    def test_edits_reorder_duplicates_deletion_missing_and_archived(self):
        state=b.fixture(10)
        for i in range(30):
            state['blog_records'].reverse()
            state['blog_records'][0]['status']='Published' if i%2 else 'Draft'
            state=self.compare(state)
        duplicate=copy.deepcopy(state['blog_records'][0]);duplicate['status']='Archived'
        state['blog_records'].insert(0,duplicate)
        self.compare(state)
        state['blog_records'].pop()
        state['plan_items'].append(dict(id='missing',source_ref='draft:absent',status='Deferred'))
        self.compare(state)

    def test_malformed_rows_keep_old_exception_and_first_match(self):
        for bad in ({}, {'id':[]}, {'id':12}, {'id':None}):
            state=b.fixture(1);state['blog_records'].append(dict(bad,archived_at='archived'))
            self.compare(state)
            state['blog_records'].reverse()
            left,right=copy.deepcopy(state),copy.deepcopy(state)
            def result(module,value):
                try:module.sync_sources(value);return ('ok',value)
                except Exception as error:return ('error',type(error),str(error))
            self.assertEqual(result(self.old,left),result(candidate,right))

    def test_no_draft_refs_no_new_dependency_or_mutation(self):
        state=b.fixture(0)
        state['plan_items']=[dict(id='manual',source_ref='manual:x',status='Open')]
        state['blog_records']=[{'archived_at':'archived'}]
        self.compare(state)

    def test_imports_legacy_tasks_and_sources(self):
        state=b.fixture(0)
        state['blog_records']=[dict(id='new-draft',status='Draft',article_title='New synthetic draft')]
        self.compare(state,tasks=[dict(id='legacy',status='approved',title='Legacy synthetic')],
            recommendations=[dict(id='recommendation',status='rejected',recommended_action='Synthetic recommendation')])

    def test_real_load_readonly_and_inputs_unchanged(self):
        state=b.fixture(1000);before=copy.deepcopy(state)
        self.assertEqual(b.load(self.old,state),b.load(candidate,state))
        self.assertEqual(state,before)

    def test_concurrent_independent_sessions_bounded_soak(self):
        def check(i):
            state=b.fixture(40+i%10)
            state['blog_records'][0]['status']='Published' if i%2 else 'Deferred'
            expected=b.load(self.old,state)
            for _ in range(40):self.assertEqual(expected,b.load(candidate,state))
            return True
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertTrue(all(pool.map(check,range(24))))

    def test_plan_nonadmin_filter_and_failed_store_load(self):
        import benchmark_plan_sync as bench
        from streamlit.testing.v1 import AppTest
        source=bench.APP.replace('ui.plan(b.USER,state,Store(),None)',
            "state['plan_items'][0]['admin_only']=True\nui.plan({'id':'synthetic-staff','role':'staff','is_active':True},state,Store(),None)")
        outputs=[]
        for variant in ('baseline','candidate'):
            app=AppTest.from_string(source);app.query_params['variant']=variant;app.run(timeout=60)
            self.assertFalse(app.exception,str(app.exception))
            self.assertEqual(len(next(x for x in app.selectbox if x.label=='Task').options),999)
            outputs.append(app.dataframe[0].value.to_dict())
        self.assertEqual(outputs[0],outputs[1])
        class Backend:
            @staticmethod
            def connect():raise OSError('synthetic read failure')
        for module in (self.old,candidate):
            with self.assertRaisesRegex(module.workspace.SEOStoreError,'Saved SEO work could not be loaded'):
                module.SharedSEOStore(Backend()).load()
