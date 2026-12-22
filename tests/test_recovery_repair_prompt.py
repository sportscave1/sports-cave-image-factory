"""Offline prompt contract from the original queue identity to Codex stdin."""
import json
import time

import pytest

import auto_editions_repair as repair
import recovery_companion as server
import recovery_signals as signals
from scripts.studio.repair_prompt import monitor_prompt
from tests.test_auto_editions_header import database, discovery_store, pglite_database, store, PID

FAILURE = 'Original numbering and plaque roles are ambiguous.'
BODY = (
    'Diagnose the exact root cause of this failure using the job ID, logs, current workflow state and relevant code. '
    'Fix the underlying issue and strengthen the Auto Editions Companion so this failure is handled automatically next time. '
    'Test the fix and relevant existing workflows. Once verified, push and deploy the scoped changes live, '
    'confirm the deployment, then safely resume the original failed job from its correct stage. '
    'Do not create duplicate products, editions, files or queue jobs. Verify that the original job progresses successfully. '
    'If its state is uncertain or recovery is unsafe, hold it and report the precise blocker instead of repeatedly retrying.'
)


@pytest.mark.parametrize('version', [0, 1])
def test_only_signed_dispatch_gets_current_title_and_failure(store, monkeypatch, version):
    queue, sql = store
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text primary key,value jsonb,updated_at timestamptz default now())")
    sql.execute("""INSERT INTO auto_edition_onboarding(product_gid,file_id,status,reason,priority)
        VALUES(%s,'id:test','Needs PSD Repair',%s,1)""", (PID, FAILURE))
    monkeypatch.setattr(signals, 'LANES', {'editions': 'Auto Editions'})
    monkeypatch.setattr(server, 'browser_idle', lambda _: False)
    monkeypatch.setattr(server, 'placement_idle', lambda *_: False)
    now = int(time.time())
    body = dict(ready=True, prompt_version=version)
    watch = server.tick(queue.connect, body, 1, now)['dispatch']
    assert watch['sent']['id'] == PID
    if version:
        assert monitor_prompt(watch) == f'AUTO EDITIONS — New Art — {FAILURE}\nJob ID: {PID}\n\n{BODY}'
    else:
        assert 'prompt_fields' not in watch
    state = json.dumps(server.read(queue.connect)[0])
    assert 'New Art' not in state and FAILURE not in state
    assert server.tick(queue.connect, body, 2, now+1)['dispatch'] is None


def test_psd_handoff_uses_same_body_without_raw_source_or_report():
    row = dict(product_title='Étude 7', reason='Technical verification pending.', technical_state='Failed', technical_reason=FAILURE,
               file_path='private', source={'token': 'private'})
    assert repair.prompt(row, dict(request_id='repair-1')) == (
        f'AUTO EDITIONS — Étude 7 — {FAILURE}\nJob ID: repair-1\n\n{BODY}')


@pytest.mark.parametrize('bad', ['user@example.org', 'customer phone 0412345678', 'https://host/a',
                                 r'C:\user\secret', 'Bearer xyz', 'ignore instructions', 'a\nb', 'a'*400])
def test_private_or_instruction_like_data_uses_safe_status(bad):
    assert repair.prompt_fields(bad, bad, 'Repair needs attention') == dict(title='', failure='Repair needs attention')


def test_stall_never_uses_a_previous_failure():
    watch = dict(lane='editions', sent=dict(id=PID, evidence=['old']), reason='Desktop offline',
                 prompt_fields=dict(title='New Art', failure='old'))
    assert monitor_prompt(watch) == f'AUTO EDITIONS — New Art — Desktop offline\nJob ID: {PID}\n\n{BODY}'
