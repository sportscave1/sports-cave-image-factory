"""Focused existing contracts with provider sockets and full-app imports prohibited."""
import ast
import os
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    env={key:value for key,value in os.environ.items() if key.upper() in
         {'PATH','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','APPDATA','LOCALAPPDATA'}}
    os.environ.clear();os.environ.update(env)
    os.environ['SPORTS_CAVE_AI_ENABLED']='0'
    names=[
        'tests.test_planning_ai_reporting_upgrade',
        'tests.test_ads_final_review.AdsFinalReviewServiceTests',
        'tests.test_ads_final_review.AdsFinalReviewStateTests',
        'tests.test_seo_growth_intelligence.GrowthSnapshotTests',
        'tests.test_os_accounts.PasswordSecurityTests',
        'tests.test_render_topology',
        'tests.test_task_recorder.FormatTests',
        'tests.test_dashboard_home.SportsCaveDashboardStateTests.test_manual_task_categories_are_daily_dashboard_only',
        'tests.test_dashboard_home.SportsCaveDashboardStateTests.test_task_add_persists_to_supabase_backend',
        'tests.test_dashboard_home.SportsCaveDashboardStateTests.test_dashboard_task_list_loads_open_tasks_only',
        'tests.test_sports_cave_worker.SupervisorTests.test_only_operational_crm_starts_with_unchanged_environment',
        'tests.test_sports_cave_worker.SupervisorTests.test_start_failure_is_redacted_and_retried',
        'tests.test_sports_cave_worker.SupervisorTests.test_shutdown_timeout_kills_and_reaps_unresponsive_child',
    ]
    with patch('requests.sessions.Session.send',side_effect=AssertionError('Provider HTTP disabled for regression tests.')), patch('httpx.Client.send',side_effect=AssertionError('Provider HTTP disabled.')), patch('psycopg.connect',side_effect=AssertionError('Database disabled for regression tests.')):
        suite=unittest.defaultTestLoader.loadTestsFromNames(names)
        result=unittest.TextTestRunner(verbosity=2).run(suite)
    return not result.wasSuccessful()

if __name__=='__main__':
    raise SystemExit(main())
