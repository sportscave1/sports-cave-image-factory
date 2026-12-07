"""Isolated native page rendering; never run app.py or sports_cave_server.py."""
import copy
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from streamlit.testing.v1 import AppTest
from os_ai.common import DEFAULT_CONFIG
from tests.test_os_ai_core import ADMIN


class PageTests(unittest.TestCase):
    def app(self, route):
        source = 'import streamlit as st\nfrom os_ai.page import render\nrender(st,' + repr(ADMIN) + ',' + repr(route) + ')'
        store=Mock()
        store.config.return_value=copy.deepcopy(DEFAULT_CONFIG)
        store.usage.return_value=[];store.usage_history.return_value=[];store.list.return_value=[]
        store.connection_state.return_value={};store.worker_state.return_value={}
        access=Mock();access.visible.return_value=False
        from os_ai.automation import seed
        store.create.side_effect=lambda kind,owner,body,**kwargs: {
            'id':'workflow-'+body.get('kind','fixture'),'owner_id':owner,'version':1,'body':body}
        with patch.dict(os.environ,{'SPORTS_CAVE_AI_ENABLED':'1'},clear=False), patch('os_ai.page.Store',return_value=store), patch('os_ai.page.Access',return_value=access), patch('os_ai.page.Jobs') as jobs:
            jobs.return_value.list.return_value=[]
            result=AppTest.from_string(source).run(timeout=15)
        self.assertEqual(len(result.exception),0,[str(e) for e in result.exception])
        return result

    def test_settings_has_native_controls_no_secret_input(self):
        app=self.app('AI Settings')
        self.assertIn('Test Connection',[b.label for b in app.button])
        self.assertIn('Disable OS AI generation',[b.label for b in app.button])
        self.assertEqual([v.label for v in app.text_input],['Responses API model ID'])

    def test_assistant_empty_state_and_persistent_conversation_control(self):
        app=self.app('AI Assistant')
        self.assertIn('New conversation',[b.label for b in app.button])
        self.assertTrue(any('Create a conversation' in i.value for i in app.info))

    def test_brief_generate_control(self):
        app=self.app('AI Daily Brief')
        self.assertIn('Generate Report Now',[b.label for b in app.button])

    def test_automations_render_disabled_policies_and_recorder_boundary(self):
        app=self.app('AI Automations')
        self.assertFalse(app.error)
        self.assertEqual(len([v for v in app.checkbox if v.label=='Enabled']),4)
        self.assertTrue(all(not v.value for v in app.checkbox if v.label=='Enabled'))
        self.assertEqual(len(app.tabs),4)
        self.assertTrue(any('Local desktop playback has not been validated' in w.value for w in app.warning))

    def test_rollout_settings_exclude_existing_ai_features(self):
        app = self.app('AI Settings')
        labels = {checkbox.label for checkbox in app.checkbox}
        self.assertTrue({'Assistant', 'Brief', 'Recorder', 'Connection Test'} <= labels)
        self.assertTrue({'Planning', 'Ad Review', 'Seo'}.isdisjoint(labels))
        root = Path(__file__).resolve().parents[1]
        for name in ('planning_ai.py', 'ads_final_review.py', 'seo_growth_intelligence.py'):
            self.assertNotIn('os_ai.', (root / name).read_text(encoding='utf-8-sig'))
