"""Source-bound role review and one signed, deferred handoff. Offline only."""
from copy import deepcopy
from datetime import datetime
import json
import time
from unittest.mock import patch

import pytest

import auto_editions_repair as repair
import auto_editions_role_evidence as roles
from auto_editions_onboarding import detect_roles
import recovery_companion as server
import recovery_signals as signals
from tests.test_auto_editions_header import database, discovery_store, pglite_database, store, PID
from tests.test_ordered_design_recovery import resolved_inspection

SOURCE = dict(product_gid='gid://shopify/Product/8181409382707', file_id='id:u1tYiAa2O-AAAAAAAAEJTg',
              revision='01663404a243a32000000036d367e13',
              content_hash='e02d23aa4e24708fe7ad9a2710f52fd6597864fab87ce617bc993f09df5c4b1a')
ERROR = 'A unique recognised collector plaque is required; manual role review needed.'


def test_verified_seal_and_separate_number():
    entry = roles.resolution(SOURCE)
    assert entry['source_sha256'] == '43f8e4e938774155de7befcfe150404206871c887a6673d516a41169a2940e89'
    assert entry['source_dimensions'] == [7016, 4961]
    assert entry['number'] == dict(name='#006/100', layer_id=221, bounds_px=[416, 562, 703, 598], kind='text')
    assert entry['plaque'] == dict(name='Generative Fill 5', layer_id=225, bounds_px=[153, 64, 966, 885], kind='smart_object')
    report = resolved_inspection(entry)
    before = deepcopy(report)
    with pytest.raises(ValueError, match='recognised collector plaque'):
        detect_roles(report, 100)
    assert detect_roles(report, 100, source=SOURCE)['reference_number'] == 6
    assert report == before
    row = dict(product_gid=SOURCE['product_gid'], file_id=SOURCE['file_id'], status='Needs PSD Repair',
               priority=2, source=SOURCE, updated_at=datetime.fromisoformat('2026-12-22T22:16:50.802578+00:00'))
    assert roles.reviewed_checkpoint(row)
    for diff in (dict(priority=0), dict(file_id='different'), dict(preparation_hash='saved'),
                 dict(updated_at=row['updated_at'].replace(microsecond=0)), dict(replacement={'stage':'Failed'}),
                 dict(source=dict(SOURCE, revision='other'))):
        assert not roles.reviewed_checkpoint(dict(row, **diff))


@pytest.mark.parametrize('change', ['revision', 'bytes', 'visibility', 'bounds', 'id', 'geometry', 'font', 'lock'])
def test_changed_roles_fail_closed(change):
    report = resolved_inspection(roles.resolution(SOURCE))
    num, seal = report['layers']
    source = dict(SOURCE)
    if change == 'revision': source['revision'] = 'new'
    if change == 'bytes': source['content_hash'] = '0'*64
    if change == 'visibility': seal['visible'] = False
    if change == 'bounds': seal['bounds_px'][0] += 1
    if change == 'id': seal['layer_id'] += 1
    if change == 'geometry': report['document']['width_px'] += 1
    if change == 'font': num['fonts'][0]['installed'] = False
    if change == 'lock': num['locked'] = True
    with pytest.raises(ValueError):
        detect_roles(report, 100, source=source)


@pytest.mark.parametrize('outcome', ['resume', 'blocked', 'changed'])
def test_new_proof_reopens_once_and_waits_for_native_worker(store, monkeypatch, tmp_path, outcome):
    queue, sql = store
    source = dict(SOURCE, product_gid=PID, file_id='id:fixture', revision='synthetic')
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text primary key,value jsonb,updated_at timestamptz default now())")
    sql.execute("INSERT INTO auto_edition_preparation_hosts(token_hash,actor_id,session_version,last_seen_at) VALUES('synthetic','fixture','1',now())")
    sql.execute("""INSERT INTO auto_edition_onboarding(product_gid,file_id,source,status,reason,priority,lease_until)
        VALUES(%s,'id:fixture',%s::jsonb,'Needs PSD Repair',%s,2,now()+interval '10 minutes') RETURNING updated_at""",
        (PID, json.dumps(source), ERROR))
    at = sql.fetchone()['updated_at'].isoformat()
    monkeypatch.setattr(signals, 'LANES', {'editions': 'Auto Editions'})
    monkeypatch.setattr(server, 'browser_idle', lambda _: False)
    monkeypatch.setattr(server, 'placement_idle', lambda *_: False)
    now = int(time.time())
    def tick(n, **extra):
        return server.tick(queue.connect, dict(ready=True, prompt_version=1, **extra), n, now+n)['dispatch']
    old = tick(1)
    assert old and not old['sent'].get('reviewed_roles')
    tick(2, result=dict(incident=old['incident'], ok=False, message='Missing evidence'))
    assert tick(3) is None
    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps(dict(resolutions=[dict(roles.resolution(SOURCE),source=source,recovery_checkpoint=at)])))
    monkeypatch.setattr(roles, 'REGISTRY', registry)
    new = tick(4)
    assert new['incident'] != old['incident'] and new['sent']['reviewed_roles']
    assert new['prompt_fields']['failure'] == ERROR
    assert tick(5, check=new['incident']) is None
    with patch('auto_editions_recovery.native_runtime'), patch('auto_editions_recovery.resize_fix_available') as ready, patch.object(repair,'request') as request:
        ready.return_value = True
        assert tick(6, result=dict(incident=new['incident'],ok=outcome!='blocked',retry=True)) is None
        request.assert_not_called()
        ready.return_value = False
        sql.execute("UPDATE auto_edition_onboarding SET lease_until=NULL")
        assert tick(7) is None
        request.assert_not_called()
        if outcome == 'changed':
            sql.execute("UPDATE auto_edition_onboarding SET source=NULL")
        ready.return_value = True
        assert tick(8) is None and tick(9) is None
        if outcome == 'resume':
            request.assert_called_once_with(queue.connect, PID, 'auto-editions-repair', new['incident'],
                                            recovery_at=at, reviewed_roles=True)
        else:
            request.assert_not_called()
