"""Saved-source reconciliation retains identity, visibility and fresh edits."""
from copy import deepcopy
from hashlib import sha256
import unittest

import seo_phase1 as model
import seo_workspace as workspace


class SavedWorkIdentityTests(unittest.TestCase):
    def setUp(self):
        self.state = workspace.default_state()

    def test_repeated_sources_are_linked_once_and_order_is_preserved(self):
        tasks = [{'id': 'a', 'title': 'First', 'status': 'draft'},
                 {'id': 'b', 'title': 'Second', 'status': 'approved'}]
        self.assertEqual(model.import_saved_work(self.state, tasks=tasks + tasks), 2)
        before = deepcopy(self.state)
        self.assertEqual(model.import_saved_work(self.state, tasks=tasks), 0)
        self.assertEqual(self.state, before)
        self.assertEqual([r['title'] for r in self.state['plan_items']], ['First', 'Second'])
        self.assertEqual([r['admin_only'] for r in self.state['plan_items']], [True, False])

    def test_links_removed_between_calls_are_not_cached(self):
        task = {'id': 'one', 'title': 'One'}
        model.import_saved_work(self.state, tasks=[task])
        self.state['plan_items'].clear()
        self.assertEqual(model.import_saved_work(self.state, tasks=[task]), 1)

    def test_legacy_draft_link_and_archived_sources_survive(self):
        self.state['plan_items'] = [{'id': 'manual', 'draft_id': 'draft-1'}]
        self.state['blog_records'] = [{'id': 'draft-1'}, {'id': 'archived', 'archived_at': '2026-01-01'}]
        self.state['link_plans'] = [{'id': 'links', 'title': 'Links'}]
        self.assertEqual(model.import_saved_work(self.state), 1)
        self.assertEqual(self.state['plan_items'][0], {'id': 'manual', 'draft_id': 'draft-1'})
        self.assertEqual(self.state['plan_items'][1]['source_ref'], 'link_plan:links')

    def test_rebound_reference_retains_another_rows_duplicate_link(self):
        # A deterministic task ID can already exist for an older identity.
        ref = 'growth_task:new'
        identity = 'seo-source-' + sha256(ref.encode()).hexdigest()[:32]
        self.state['plan_items'] = [
            {'id': identity, 'source_ref': 'growth_task:old', 'fingerprint': 'old', 'status': 'Done'},
            {'id': 'other', 'source_ref': 'growth_task:old', 'status': 'Done'}]
        count = model.import_saved_work(self.state, tasks=[{'id': 'new'}, {'id': 'old'}])
        self.assertEqual(count, 1)
        self.assertEqual([r['source_ref'] for r in self.state['plan_items']], [ref, 'growth_task:old'])

    def test_rebound_last_reference_can_be_linked_again_in_same_call(self):
        ref = 'growth_task:new'
        self.state['plan_items'] = [{
            'id': 'seo-source-' + sha256(ref.encode()).hexdigest()[:32],
            'source_ref': 'growth_task:old', 'fingerprint': 'old', 'status': 'Done'}]
        self.assertEqual(model.import_saved_work(self.state, tasks=[{'id': 'new'}, {'id': 'old'}]), 2)
        self.assertEqual([r['source_ref'] for r in self.state['plan_items']], [ref, 'growth_task:old'])

    def test_closed_sources_still_deduplicate_and_namespaces_remain_distinct(self):
        model.import_saved_work(self.state, tasks=[{'id': 'same'}])
        self.state['plan_items'][0]['status'] = 'Done'
        self.assertEqual(model.import_saved_work(self.state, tasks=[{'id': 'same'}],
                                                recommendations=[{'id': 'same'}]), 1)
        self.assertEqual(len(self.state['plan_items']), 2)
