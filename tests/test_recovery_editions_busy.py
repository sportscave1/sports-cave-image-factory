"""Synthetic signed checkpoint, read-only readiness and fenced native recovery."""
from datetime import datetime, timezone
import json
import subprocess
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

import auto_editions_recovery as recovery
import recovery_companion as server
import recovery_signals as signals
from scripts.studio import recovery_desktop as desktop, recovery_fix as agent
from tests.test_auto_editions_backlog_recovery import (
    backlog, operations, telemetry, continuous, store, database, pglite_database,
    source_job, metadata, resize_runtime, CONFIG)
from tests.test_recovery_companion import job, feed, NOW

BUSY = 'Photoshop inspection failed: Photoshop is busy before script dispatch (HRESULT 0x8001010A)'


@pytest.mark.parametrize('detail,code', [
    (BUSY, 'PHOTOSHOP_BUSY'),
    (BUSY.replace('0x8001010A', '0x80010001'), 'PHOTOSHOP_BUSY'),
    ('Photoshop inspection failed: scratch disk full', 'SCRATCH_DISK'),
    ('Photoshop inspection failed: 0x800706BE private-customer', 'PHOTOSHOP_RPC'),
    ('Photoshop inspection failed: 0x80080005', 'PHOTOSHOP_ACTIVATION')])
def test_report_explains_boundary_without_free_text(detail, code):
    point = job(lane='editions', detail=detail)
    assert code in point['evidence']
    assert ('Inspection before dispatch' in point['evidence']) == (code == 'PHOTOSHOP_BUSY')
    assert 'private-customer' not in json.dumps(point)
    assert not signals.busy_inspection(detail + ' uncertain')
    assert not signals.busy_inspection(detail.replace('inspection','export'))


def test_following_attempt_can_dispatch_once():
    state = dict(started=NOW)
    saved = job(lane='editions', detail=BUSY)
    def observe(row, n):
        signals.observe(state, dict(editions=feed(row)), NOW+n)
        return signals.candidate(state, NOW+n)
    first = observe(saved, 0)
    first.update(status='Needs attention', sent=saved)
    assert not observe(saved, 1)
    assert not observe(job(lane='editions', state='running'), 2)
    second = observe(dict(saved, updated='2027-01-18T00:00:00+00:00'), 3)
    assert second and first['incident'] != second['incident']


def test_signed_busy_dispatch_to_one_recovered_inspection(backlog, monkeypatch, tmp_path):
    d, sql = backlog
    pid, src = source_job(d, sql, 3912, BUSY)
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())")
    sql.execute("SELECT updated_at FROM auto_edition_onboarding WHERE product_gid=%s", (pid,))
    update = sql.fetchone()['updated_at']
    point = job(lane='editions', detail=BUSY, id=pid, updated_at=update.isoformat())
    monkeypatch.setattr(server, 'snapshot', lambda *_: dict(
        editions=feed(point), design=feed(), upload=feed(), ads=feed()))
    monkeypatch.setattr(server, 'browser_idle', lambda _:False)
    monkeypatch.setattr(recovery, 'native_runtime', lambda _:resize_runtime())
    monkeypatch.setattr('auto_editions_colour_store.configuration', lambda _: CONFIG)
    monkeypatch.setattr(desktop, 'PROJECT', tmp_path)
    now = int(datetime.now(timezone.utc).timestamp()) + 1
    def tick(n, **body):
        return server.tick(d.connect, body, now+n, now+n)
    def scan():
        return recovery.scan(d.connect, metadata)
    response = tick(0, ready=True, photoshop_probe=True)
    assert response['check_photoshop']
    report = response['dispatch']
    incident = report['incident']
    folder = tmp_path / incident
    folder.mkdir()
    desktop.save(folder/'report.json', report)
    notices, links = [], []
    for _ in range(2):
        assert desktop.scan(tmp_path, tmp_path, links.append, time.time(),
                            lambda _, r:notices.append(r['incident'])) == {}
    assert len(links) == 1 and notices == [incident]
    assert 'method lookup' in parse_qs(urlsplit(links[0]).query)['prompt'][0]
    assert scan() == []
    assert tick(1, check=incident)['allowed']
    tick(2, photoshop_probe=True, photoshop_ready=False)
    assert scan() == []
    tick(3, photoshop_probe=True, photoshop_ready=True,
         result=dict(incident=incident, ok=True, retry=True))
    assert scan() == [pid]
    assert scan() == []
    assert d.queue.claim('fixture')['product_gid'] == pid
    assert d.queue.claim('another') is None
    point['state'] = 'running'
    tick(4, photoshop_probe=True)
    point['state'] = 'failed'
    # A changed checkpoint cannot spend the prior observation.
    sql.execute("""UPDATE auto_edition_onboarding SET status='Blocked',reason=%s,source=%s::jsonb,
        updated_at=now()+interval '1 second',lease_token=NULL,lease_until=NULL WHERE product_gid=%s""",
        (BUSY,json.dumps(src),pid))
    sql.execute("UPDATE auto_edition_onboarding_audit SET created_at=now()-interval '1 hour' WHERE event=%s",(recovery.EVENT,))
    assert scan() == []
    sql.execute("SELECT updated_at FROM auto_edition_onboarding WHERE product_gid=%s", (pid,))
    point['updated'] = sql.fetchone()['updated_at'].isoformat()
    second = tick(5, ready=True, photoshop_probe=True)['dispatch']
    assert second and tick(6, check=second['incident'])['allowed']
    tick(7, photoshop_probe=True, photoshop_ready=True)
    sql.execute("INSERT INTO app_settings(key,value) VALUES('recovery_fix:enabled','false')")
    assert scan() == []
    sql.execute("DELETE FROM app_settings WHERE key='recovery_fix:enabled'")
    assert scan() == [pid]
    assert not scan()
    assert recovery.budget([dict(detail={}),dict(detail={})], 2).startswith('Retry limit')


def test_readiness_timeout_is_not_an_inspection(monkeypatch):
    with patch.object(agent,'run',side_effect=subprocess.TimeoutExpired('probe',5)) as run:
        assert not agent.photoshop_ready()
        assert run.call_count == 1 and run.call_args.kwargs['timeout'] == 5


def test_registry_contention_only_retries_a_confirmed_refusal(monkeypatch):
    occupied = subprocess.CalledProcessError(1,'cmd',stderr=b'Studio: Registry occupied. Retry later.')
    other = subprocess.CalledProcessError(1,'cmd',stderr=b'uncertain')
    with patch.object(agent,'studio',side_effect=[occupied,other]) as run, patch.object(agent.time,'sleep'):
        with pytest.raises(subprocess.CalledProcessError) as err:
            agent.task_for('editions', 'fixture')
        assert err.value is other and run.call_count == 2
