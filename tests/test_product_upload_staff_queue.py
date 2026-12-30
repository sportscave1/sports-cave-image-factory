from pathlib import Path
import json
from uuid import uuid4

import pytest

import product_upload_staff_queue as queue
from test_auto_editions_jobs import database


@pytest.fixture
def store(database, monkeypatch):
    jobs, cursor = database
    sql = Path(__file__).resolve().parents[1] / 'migrations' / '20261117110000_product_upload_staff_queue.sql'
    cursor.execute(sql.read_text(encoding='utf8'))
    cursor.execute(sql.with_name('20261118070000_product_upload_manual_restart.sql').read_text(encoding='utf8'))
    cursor.execute('CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())')
    monkeypatch.setattr(queue, 'connect', jobs.connect)
    monkeypatch.setattr('design_review_validation.final_psd', lambda source: True)
    return jobs.connect


def submit(actor, revision='A'):
    return queue.enqueue({'id': actor}, {'id': 'id:original', 'rev': revision}, 'Design', 'NFL Wall Art')


CHAT = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/c/00000000-0000-0000-0000-000000000002'


def test_temporary_tick_failure_is_retryable_and_logs_only_the_error_category(monkeypatch, caplog):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from companion_poll_transaction import PollBusy
    def busy(*args):
        raise PollBusy('synthetic private provider detail')
    monkeypatch.setattr(queue, 'tick', busy)
    app = Starlette(routes=[Route('/tick', queue.tick_route, methods=['POST'])])
    with TestClient(app) as client:
        response = client.post('/tick', json={}, headers={'Authorization':'Bearer '+'x'*43})
    assert response.status_code == 503
    assert response.headers['Retry-After'] == '1'
    assert 'upload_poll_retry error_type=PollBusy' in caplog.text
    assert 'synthetic private provider detail' not in caplog.text + response.text


@pytest.mark.parametrize('stage,detail,phase,label', [
    (2, 'Generating mockups · 2 of 5', 'generate', '2/5'),
    (2, 'Ready', 'generate', 'awaiting save'),
    (3, 'Ready · 5 of 5', 'save', 'Dropbox save complete'),
    (4, 'ChatGPT handoff unconfirmed · check the existing conversation', 'review', 'unconfirmed'),
    (5, 'ChatGPT · Office · one room at a time', 'room', '2/3 Office'),
    (5, 'Living Room · Companion preparing empty frame and Photoshop placement', 'placement', '3/3 Living Room'),
    (5, 'Could not verify publication or PSD mapping.', 'retry', 'retrying'),
    (5, 'Room held for manual review.', 'review', 'Needs review'),
    (5, queue.APPROVAL_WAIT, 'approval', 'Approval needed'),
    (7, 'ChatGPT reported an upload failure: MODERATION', 'error', 'MODERATION'),
    (7, queue.ROOM_READY, 'review', '8/8'),
    (6, 'Original PSD mapped', 'complete', 'Published and PSD mapped'),
])
def test_display_checkpoint_preserves_action_identity(stage, detail, phase, label):
    from datetime import datetime, timezone
    from companion_status_payload import payload
    row = dict(id=uuid4(), dispatch_id=uuid4(), title='Art', stage=stage, message=detail,
               updated_at=datetime.now(timezone.utc), storefront='')
    status = payload(dict(jobs=[queue.display_job(row)], upload_polling=True, upload_report_at=123))
    job = status['jobs'][0]
    assert job['phase'] == phase and label in job['label']
    assert job['dispatch_id'] == str(row['dispatch_id']) and job['updated_at'] == row['updated_at'].isoformat()
    assert status['upload_report_at'] == 123 and status['upload_polling']
    if phase in ('room','placement'):
        assert 'publication' not in job['label'] and job['checkpoint'] in (2,3)
    if detail == queue.ROOM_READY:
        assert job['room_ready']


def test_upload_status_distinguishes_live_publication_from_final_mapping():
    from datetime import datetime, timedelta, timezone
    from companion_status_payload import payload
    row = dict(id=uuid4(), intake_id=uuid4(), stage=5, title='Art', updated_at=datetime.now(timezone.utc),
               storefront='https://example.org/product')
    for detail, phase in [('Shopify published · waiting for Edition Ops sync', 'sync'),
                          ('Shopify published · waiting for the complete Dropbox WebP package', 'files'),
                          ('Shopify published · companion is mapping the original PSD', 'mapping'),
                          ('Companion mapping needs attention. Retrying the saved PSD.', 'retry')]:
        job = queue.display_job(dict(row, message=detail))
        assert job['phase'] == phase and job['stage'] == 5 and job['percent'] < 100
    delayed = queue.display_job(dict(row, updated_at=row['updated_at']-timedelta(minutes=11),
                                     message='Shopify published · waiting for Edition Ops sync'))
    assert delayed['label'] == 'Shopify live · Edition Ops sync delayed'
    assert delayed['stalled'] and delayed['phase'] == 'stalled' and not delayed['restartable']
    assert delayed['storefront'] == row['storefront'] and 'Do not republish' in delayed['detail']
    ready = queue.display_job(dict(row, stage=7, message=queue.ROOM_READY, storefront=''))
    assert payload(dict(jobs=[ready]))['jobs'][0]['shopify_resumable']


def test_invalidation_only_for_changed_upload_receipts(store, monkeypatch):
    key = submit('owner')
    queue.tick(queue.pair({'id':'desktop'}), {})
    changed = []
    monkeypatch.setattr(queue._HEADER_DISPLAYS, 'invalidate_matching', lambda predicate: changed.append(True))
    for stage, message in [(2,'Generating'), (2,'Generating'), (7,'Renderer stopped'), (2,'Late')]:
        queue.advance(key, 'desktop', stage, message)
    assert changed == [True, True]
    assert queue.requested_status({'id':'owner'}, key)['job']['phase'] == 'error'


def test_chat_links_are_private_attempt_bound_and_do_not_fake_progress(store, monkeypatch):
    key = submit('owner')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    queue.advance(key, 'desktop', 4)
    before = queue.requested_status({'id':'owner'}, key)['job']
    queue.tick(token, dict(id=str(key), chat_url=CHAT))
    current = queue.requested_status({'id':'owner'}, key)['job']
    assert current['chat_url'] == CHAT
    assert current['updated_at'] == before['updated_at']
    assert queue.list_jobs('owner')['jobs'][0]['chat_url'] == CHAT
    assert queue.list_jobs('unrelated')['jobs'] == []
    with pytest.raises(PermissionError):
        queue.requested_status({'id':'unrelated'}, key)
    for invalid in (CHAT.replace('chatgpt.com/', 'chatgpt.com.evil.test/'), CHAT+'?secret=1', 'javascript:alert(1)'):
        queue.tick(token, dict(id=str(key), chat_url=invalid))
    assert queue.list_jobs('owner')['jobs'][0]['chat_url'] == CHAT
    stopped = queue.cancel(key, {'id':'owner'}, current['updated_at'], current['dispatch_id'])
    fresh = queue.restart(key, {'id':'owner'}, stopped['updated_at'])
    assert fresh['dispatch_id'] != str(key)
    assert queue.list_jobs('owner')['jobs'][0]['chat_url'] == ''
    queue.tick(token, dict(id=str(key), chat_url=CHAT))
    assert queue.list_jobs('owner')['jobs'][0]['chat_url'] == ''


def test_fast_cancel_check_authenticates_without_claiming_or_verifying(store, monkeypatch):
    first, second = submit('owner','A'), submit('owner','B')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    before = queue.requested_status({'id':'owner'}, first)['job']
    assert queue.tick(token, dict(id=str(first),control='cancel')) == {}
    with pytest.raises(PermissionError):
        queue.tick('wrong-token', dict(id=str(first),control='cancel'))
    queue.cancel(first, {'id':'owner'}, before['updated_at'], before['dispatch_id'])
    monkeypatch.setattr(queue, 'desktop_tick', lambda *a: pytest.fail('Stop checks must not claim the next upload'))
    monkeypatch.setattr(queue, 'verify', lambda *a: pytest.fail('Stop checks must not wait for providers'))
    assert queue.tick(token, dict(id=str(first),control='cancel')) == {'stop':{'id':str(first)}}
    assert queue.requested_status({'id':'owner'}, second)['job']['stage'] == 0


@pytest.mark.parametrize('cleanup_failure', ['locked', 'disconnected'])
def test_cancel_receipt_survives_busy_provider_locks_and_fences_late_workers(store, monkeypatch, cleanup_failure):
    from product_upload_intake import Intakes
    first, second = submit('owner','A'), submit('owner','B')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    intake = uuid4()
    with store() as conn, conn.cursor() as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS product_upload_intakes(
            id uuid PRIMARY KEY,actor_id text,mode text,data jsonb,updated_at timestamptz DEFAULT now())''')
        cur.execute('INSERT INTO product_upload_intakes(id,actor_id,mode,data) VALUES(%s,%s,%s,%s::jsonb)',
                    (intake,'desktop','NEW',json.dumps({'staff_upload_attempt':str(first)})))
    queue.advance(first, 'desktop', 2, intake=intake)
    class BusyProvider(Exception):
        sqlstate = '55P03'
    error = BusyProvider() if cleanup_failure == 'locked' else ConnectionError('Synthetic cleanup connection lost')
    monkeypatch.setattr(queue, '_finish_cancel', lambda *a, **kw: (_ for _ in ()).throw(error))
    before = queue.requested_status({'id':'owner'}, first)['job']
    stopped = queue.cancel(first, {'id':'owner'}, before['updated_at'], before['dispatch_id'])
    assert stopped['cancelled'] and not stopped['cancellable']
    assert not stopped['restartable']
    assert queue.requested_status({'id':'owner'}, first)['job']['cancelled']
    assert queue.worker_job(str(first), 'desktop') is None
    assert queue.tick(token, dict(id=str(first),control='cancel')) == {'stop':{'id':str(first)}}
    queue.advance(first, 'desktop', 6, 'Late completed result', allowed=[2])
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT stage FROM product_upload_staff_jobs WHERE id=%s', (first,))
        assert cur.fetchone()['stage'] == 2  # The receipt blocks late completion before cleanup.
    with pytest.raises(ValueError, match='cancelled'):
        with Intakes(store).locked(str(intake), 'desktop'):
            pytest.fail('A cancelled intake must not begin another provider operation')
    assert queue.desktop_tick(token)['id'] == second
    done = queue.requested_status({'id':'owner'}, first)['job']
    assert done['cancelled'] and done['restartable']


def test_cancelled_waiting_receipt_is_excluded_from_header_counts_before_cleanup(store, monkeypatch):
    import companion_header, auto_editions_header, orders_companion_header
    monkeypatch.setattr(companion_header, 'enrich_queues', lambda value: value)
    monkeypatch.setattr(auto_editions_header, 'snapshot', lambda *a: {})
    def order_snapshot(connect, *, editions):
        assert editions == {}
        return {}
    monkeypatch.setattr(orders_companion_header, 'snapshot', order_snapshot)
    first, second = submit('owner','A'), submit('owner','B')
    token = queue.pair({'id':'desktop'})
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE IF NOT EXISTS morning_design_jobs(stage smallint)')
        cur.execute('CREATE TABLE IF NOT EXISTS morning_design_control(singleton boolean,enabled boolean)')
    monkeypatch.setattr(queue, '_finish_cancel', lambda *a, **kw: (_ for _ in ()).throw(ConnectionError()))
    before = queue.requested_status({'id':'owner'}, first)['job']
    queue.cancel(first, {'id':'owner'}, before['updated_at'], before['dispatch_id'])
    assert queue.header_queue_status()['upload']['waiting'] == 1
    assert queue.desktop_tick(token)['id'] == second


def test_intake_cancellation_is_rechecked_before_saving_provider_results(store, monkeypatch):
    from product_upload_intake import Intakes
    key = uuid4()
    with store() as conn, conn.cursor() as cur:
        cur.execute('''CREATE TABLE IF NOT EXISTS product_upload_intakes(
            id uuid PRIMARY KEY,actor_id text,mode text,data jsonb,updated_at timestamptz DEFAULT now())''')
        cur.execute('INSERT INTO product_upload_intakes(id,actor_id,mode,data) VALUES(%s,%s,%s,%s::jsonb)',
                    (key,'desktop','NEW',json.dumps({'staff_upload_attempt':str(uuid4())})))
    stopping = []
    monkeypatch.setattr(queue, 'cancellation_requested', lambda *a: bool(stopping))
    with pytest.raises(ValueError, match='cancelled'):
        with Intakes(store).locked(str(key), 'desktop') as (row, _):
            row['data']['late_result'] = 'must not be saved'
            stopping.append(True)
    assert 'late_result' not in Intakes(store).read(str(key), 'desktop')['data']


def test_tick_checkpoint_changes_only_with_verified_progress_and_missing_destination_releases_slot(store):
    first, second = submit('staff', 'A'), submit('staff', 'B')
    token = queue.pair({'id':'desktop-admin'})
    initial = queue.tick(token, {})['job']
    unchanged = queue.tick(token, {})['job']
    assert initial['checkpoint'] == unchanged['checkpoint']
    queue.advance(first, 'desktop-admin', 2, 'Generating mockups · 1 of 5', allowed=[1, 2, 3])
    progressing = queue.tick(token, {})['job']
    assert progressing['stage'] == 2 and progressing['checkpoint'] != initial['checkpoint']
    queue.advance(first, 'desktop-admin', 2, 'Generating mockups · 1 of 5', allowed=[1, 2, 3])
    assert queue.tick(token, {})['job']['checkpoint'] == progressing['checkpoint']
    queue.advance(first, 'desktop-admin', 7, 'No verified Dropbox output folder is selected.', allowed=[1, 2, 3])
    next_job = queue.tick(token, {'id':str(first)})
    assert next_job['job']['id'] == str(second)
    assert next_job['stop']['id'] == str(first)


def test_header_display_does_not_reconcile_or_write_stalled_jobs(store):
    key = submit('staff-one')
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET stage=4,updated_at=now()-interval '40 minutes' WHERE id=%s", (key,))
    queue.list_jobs('staff-one', display_only=True)
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT stage FROM product_upload_staff_jobs WHERE id=%s', (key,))
        assert cur.fetchone()['stage'] == 4


def test_upload_order_ignores_pending_ads_and_prefers_latest_completion(store):
    import design_publish_ad
    old=submit('staff','old');recent=submit('staff','recent');failed=submit('staff','failed')
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET stage=6,updated_at=now()-interval '1 day' WHERE id=%s",(old,))
        cur.execute("UPDATE product_upload_staff_jobs SET stage=6,updated_at=now()-interval '1 hour' WHERE id=%s",(recent,))
        cur.execute("UPDATE product_upload_staff_jobs SET stage=7 WHERE id=%s",(failed,))
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            (design_publish_ad.PREFIX+str(old),json.dumps(dict(upload=str(old),stage='generating'))))
    for actor in (None,'staff'):
        rows=queue.list_jobs(actor,display_only=True)['jobs']
        assert [r['id'] for r in rows]==[str(recent),str(old),str(failed)]
        assert rows[1]['ad']['active']
    current=submit('staff','current')
    with store() as conn, conn.cursor() as cur:
        cur.execute('UPDATE product_upload_staff_jobs SET stage=2 WHERE id=%s',(current,))
    assert queue.list_jobs(display_only=True)['jobs'][0]['id']==str(current)


def test_recent_failed_upload_is_visible_after_twenty_older_completions(store):
    completed = [submit('staff', 'complete-'+str(i)) for i in range(21)]
    failed = submit('staff', 'failed-recent')
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET stage=6,updated_at=now()-interval '1 day' WHERE id=ANY(%s)", (completed,))
        cur.execute("UPDATE product_upload_staff_jobs SET stage=7,message='Generation needs attention' WHERE id=%s", (failed,))
    for actor in (None, 'staff'):
        rows = queue.list_jobs(actor, display_only=True)['jobs']
        assert len(rows) == 20
        assert next(row for row in rows if row['id'] == str(failed))['stage'] == 7
        assert rows[0]['stage'] == 6  # Keep the existing completed-header preference.
    assert queue.list_jobs('unrelated', display_only=True)['jobs'] == []


def test_offline_requests_are_durable_private_and_claimed_once(store, monkeypatch):
    first = submit('staff-one')
    assert submit('staff-two') == first
    assert submit('staff-one') == first
    second = submit('staff-one', 'B')
    assert queue.list_jobs('unrelated')['jobs'] == []
    assert queue.list_jobs('staff-two')['jobs'][0]['stage'] == 0
    assert queue.list_jobs('staff-one')['online'] is False
    with pytest.raises(PermissionError):
        queue.desktop_tick('x' * 43)

    token = queue.pair({'id': 'desktop-admin'})
    with pytest.raises(ValueError):
        queue.pair({'id': 'different-admin'})
    assert str(queue.tick(token, {})['job']['id']) == str(first)
    assert str(queue.tick(token, {})['job']['id']) == str(first)
    assert queue.list_jobs('staff-one')['online']
    assert queue.worker_job(str(first), 'staff-one') is None

    queue.advance(first, 'desktop-admin', 1, intake=uuid4(), allowed=[1])
    queue.advance(first, 'desktop-admin', 3, allowed=[1, 2])
    queue.advance(first, 'desktop-admin', 2)
    assert queue.worker_job(str(first), 'desktop-admin')['stage'] == 3
    queue.advance(first, 'desktop-admin', 4)
    verify_calls = []
    monkeypatch.setattr(queue, 'verify', lambda job: verify_calls.append(job))
    queue.tick(token, {'id': str(first), 'state': 'submitted'})
    assert verify_calls
    assert queue.list_jobs('staff-two')['jobs'][0]['stage'] == 5
    # Production has the intake table even when a legacy receipt has no row.
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,data jsonb)')
    queue.tick(token, {'id': str(first), 'state': 'blocked', 'reason': 'PSD mapping unavailable.'})
    stopped = queue.list_jobs('staff-two')['jobs'][0]
    assert stopped['stage'] == 7
    assert stopped['detail'] == 'PSD mapping unavailable.'
    assert queue.tick(token, {})['job']['id'] == str(second)


def test_success_requires_live_product_and_exact_mapped_master(store, monkeypatch):
    import product_upload_intake
    import product_upload_mapping
    import product_upload_services
    import psd_directory
    import psd_mapping_store
    import shopify_sync
    from product_upload_identity import tag

    key = submit('staff')
    intake = uuid4()
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    queue.advance(key, 'desktop', 1, intake=intake)
    queue.advance(key, 'desktop', 4)
    pid = 'gid://shopify/Product/100'
    path = psd_directory.ROOT + '/Master.psd'
    current = {'id': 'id:original', 'content_hash': 'exact', 'path_display': path}
    mapping = {'dropbox_file_id': 'id:original', 'verified': True, 'path': path}
    listing = {'shopify_product_id': pid, 'status': 'DRAFT', 'tags': [tag(intake)],
               'online_store_url': 'https://example.com/products/design'}

    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_psd_mappings (shopify_product_gid text, dropbox_file_id text)')
        cur.execute('INSERT INTO product_psd_mappings VALUES (%s,%s)', (pid, 'id:original'))

    monkeypatch.setattr(product_upload_intake.Intakes, 'read', lambda *args: {'data': {'source': {'content_hash': 'exact'}}})
    monkeypatch.setattr(product_upload_mapping, 'read_edition', lambda *args: {'id': 1})
    monkeypatch.setattr(psd_mapping_store.STORE, 'read_one', lambda *args: mapping)
    monkeypatch.setattr(shopify_sync, 'fetch_product_by_shopify_id', lambda *args: listing)
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: type('Dropbox', (), {'metadata_if_present': lambda *args: current})())

    queue.tick(token, {'id': str(key), 'state': 'submitted'})
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 5
    listing['status'] = 'ACTIVE'
    listing['tags'] = []
    queue.tick(token, {})
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 5
    listing['tags'] = [tag(intake)]
    current['content_hash'] = 'different'
    queue.tick(token, {})
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 5
    current['content_hash'] = 'exact'
    queue.tick(token, {})
    done = queue.list_jobs('staff')['jobs'][0]
    assert done['stage'] == 6
    assert done['storefront'] == listing['online_store_url']


def test_many_publish_requests_wait_and_advance_after_failure_or_verified_success(store, monkeypatch):
    import design_review_page
    monkeypatch.setattr('design_review_validation.final_psd', lambda source: True)
    keys = [queue.enqueue({'id':'staff'}, {'id':f'id:art-{n}','rev':'R1'}, f'Artwork {n}', 'Basketball') for n in range(5)]
    token = queue.pair({'id':'desktop'})
    first = queue.tick(token, {})['job']['id']
    assert first == str(keys[0])
    assert len(queue.list_jobs('staff')['jobs']) == 5
    assert queue.tick(token, {})['job']['id'] == first
    queue.advance(keys[0], 'desktop', 7, 'Fixture failure', allowed=[1])
    second = queue.tick(token, {})['job']['id']
    assert second == str(keys[1])
    queue.advance(keys[1], 'desktop', 5, allowed=[1])
    monkeypatch.setattr(queue, 'verify', lambda job: queue.advance(job['id'], 'desktop', 6, allowed=[5]))
    queue.tick(token, {})
    assert queue.tick(token, {})['job']['id'] == str(keys[2])


@pytest.mark.parametrize('outcome', ['completed', 'blocked'])
def test_pause_finishes_current_and_holds_next_until_play(store, monkeypatch, outcome):
    first = submit('staff', 'A')
    second = submit('staff', 'B')
    token = queue.pair({'id': 'desktop'})
    assert queue.settings() == {'enabled': True}
    claimed = queue.tick(token, {})['job']
    assert claimed['id'] == str(first) and claimed['stage'] == 1
    assert queue.settings(False) == {'enabled': False}
    # Ongoing preparation is still returned to the companion while paused.
    assert queue.tick(token, {})['job'] == claimed
    queue.advance(first, 'desktop', 4)
    verified = []
    def finish(job):
        verified.append(str(job['id']))
        if outcome == 'completed':
            queue.advance(job['id'], 'desktop', 6, storefront='https://example.test/product', allowed=[5])
    monkeypatch.setattr(queue, 'verify', finish)
    result = queue.tick(token, {'id': str(first), 'state': 'submitted'})
    assert verified == [str(first)]
    if outcome == 'blocked':
        assert result['job']['stage'] == 5
        queue.tick(token, {'id': str(first), 'state': 'blocked', 'reason': 'Review needed'})
    assert queue.tick(token, {}) == {}
    assert queue.tick(token, {}) == {}
    assert queue.settings() == {'enabled': False}
    rows = {j['id']: j for j in queue.list_jobs()['jobs']}
    assert rows[str(first)]['stage'] == (6 if outcome == 'completed' else 7)
    assert rows[str(second)]['stage'] == 0
    # Re-pairing/restarting the companion cannot clear the durable pause.
    token = queue.pair({'id': 'desktop'})
    assert queue.tick(token, {}) == {}
    queue.settings(True)
    assert queue.tick(token, {})['job']['id'] == str(second)
    assert queue.tick(token, {})['job']['id'] == str(second)


def test_pause_before_pairing_holds_first_upload(store):
    key = submit('staff')
    queue.settings(False)
    token = queue.pair({'id': 'desktop'})
    assert queue.tick(token, {}) == {}
    queue.settings(True)
    assert queue.tick(token, {})['job']['id'] == str(key)


def test_manual_reset_preserves_upload_and_rejects_old_events(store, monkeypatch):
    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    assert queue.tick(token, {})['job']['id'] == str(key)
    queue.advance(key, 'desktop', 7, 'Generation failed', allowed=[1])
    stopped = queue.list_jobs('staff')['jobs'][0]
    assert stopped['restartable']
    assert queue.tick(token, {}) == {}
    with pytest.raises(PermissionError):
        queue.restart(key, {'id': 'unrelated'}, stopped['updated_at'])
    queue.settings(False)
    restarted = queue.restart(key, {'id': 'staff'}, stopped['updated_at'])
    assert restarted['id'] == str(key) and restarted['stage'] == 0
    assert queue.tick(token, {}) == {}  # reset honours Pause
    with pytest.raises(ValueError):
        queue.restart(key, {'id': 'staff'}, stopped['updated_at'])
    queue.settings(True)
    new = queue.tick(token, {'id': str(key), 'state': 'blocked'})['job']
    assert new['id'] != str(key) and new['stage'] == 1
    assert queue.worker_job(str(key), 'desktop') is None
    assert queue.worker_job(new['id'], 'desktop')
    queue.advance(key, 'desktop', 7, 'Stale tab')
    assert queue.worker_job(new['id'], 'desktop')['stage'] == 1
    queue.advance(new['id'], 'desktop', 6, allowed=[1])
    done = queue.list_jobs('staff')['jobs'][0]
    assert not done['restartable']
    with pytest.raises(ValueError):
        queue.restart(key, {'id': 'staff'}, done['updated_at'])


@pytest.mark.parametrize('reason', ['Image generation rejected', 'ChatGPT reported an upload failure: DROPBOX',
                                 'ChatGPT reported an upload failure: GENERATION'])
def test_reset_retains_intake_product_files_and_records_prior_error(store, monkeypatch, reason):
    monkeypatch.setattr('product_upload_staff_mapping.reconciled_version', lambda *args: None)
    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    intake = uuid4()
    data = dict(source={'id': 'id:original', 'rev': 'A'}, product_gid='gid://shopify/Product/100',
                mockup_saves={'receipt': 'verified-files'}, staff_mapping={'job': str(key)},
                server_artwork={'state':'Ready'}, mockups_exported=True, copied=True,
                upload_operation={'output':{'folder':'/Old output'}, 'sync_map': {'staff_job': str(key), 'lease': 'old',
                                              'moved': {'id': 'id:original'}, 'completed': ['moved']}})
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,data jsonb,updated_at timestamptz DEFAULT now())')
        cur.execute('INSERT INTO product_upload_intakes(id,data) VALUES (%s,%s::jsonb)', (intake, json.dumps(data)))
    queue.advance(key, 'desktop', 1, intake=intake)
    queue.advance(key, 'desktop', 7, reason, allowed=[1])
    stopped = queue.list_jobs('staff')['jobs'][0]
    queue.restart(key, {'id': 'staff'}, stopped['updated_at'])
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM product_upload_intakes WHERE id=%s', (intake,))
        saved = cur.fetchone()['data']
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s', (key,))
        job = cur.fetchone()
    assert str(job['intake_id']) == str(intake)
    assert saved['source'] == data['source']
    assert saved['product_gid'] == data['product_gid']
    assert 'mockup_saves' not in saved  # Prior receipts are archived; next attempt gets a fresh folder.
    assert saved['staff_upload_restarts'][0]['retired_outputs']['mockup_saves'] == data['mockup_saves']
    assert saved['staff_upload_restarts'][0]['retired_outputs']['output'] == data['upload_operation']['output']
    assert 'server_artwork' not in saved and 'output' not in saved['upload_operation']
    assert not saved['mockups_exported'] and not saved['copied']
    assert saved['staff_full_restart'] == str(job['dispatch_id'])
    assert saved['design_review']['decision'] == 'approved'
    assert saved['staff_upload_attempt'] == str(job['dispatch_id'])
    assert saved['staff_upload_restarts'][0]['reason'] == reason
    assert 'staff_mapping' not in saved  # re-armed for the new delivery only
    task = saved['upload_operation']['sync_map']
    assert task['staff_job'] == str(job['dispatch_id'])
    assert task['moved'] == {'id': 'id:original'} and task['completed'] == ['moved']
    assert 'lease' not in task


@pytest.mark.parametrize('fault', ['changed_version', 'outage', 'unauthorized'])
def test_reconciled_restart_rechecks_ownership_and_package_before_writing(store, monkeypatch, fault):
    import product_upload_staff_mapping as mapping
    key = submit('staff')
    dispatch, intake = uuid4(), uuid4()
    data = dict(source=dict(id='id:original', rev='A'),
                staff_mapping=dict(job=str(dispatch), mode='LIVE', source=dict(id='id:original', rev='A'),
                                   version='a' * 64))
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,data jsonb,mode text)')
        cur.execute("INSERT INTO product_upload_intakes VALUES(%s,%s::jsonb,'LIVE')", (intake, json.dumps(data)))
        cur.execute("UPDATE product_upload_staff_jobs SET stage=7,dispatch_id=%s,intake_id=%s,worker_actor='desktop',message='ChatGPT reported an upload failure: DROPBOX' WHERE id=%s",
                    (dispatch, intake, key))
    failed = queue.list_jobs('staff')['jobs'][0]
    reads = []
    def ready(connect, job):
        reads.append(job['id'])
        assert str(job['id']) == str(dispatch)  # Never reconcile a retired delivery.
        if fault == 'outage': raise ConnectionError('provider offline')
        if fault == 'changed_version':
            changed = dict(data, staff_mapping=dict(data['staff_mapping'], version='b' * 64))
            with store() as conn, conn.cursor() as cur:
                cur.execute('UPDATE product_upload_intakes SET data=%s::jsonb WHERE id=%s', (json.dumps(changed), intake))
        return 'a' * 64
    monkeypatch.setattr(mapping, 'reconciled_version', ready)
    expected_error = PermissionError if fault == 'unauthorized' else ConnectionError if fault == 'outage' else ValueError
    with pytest.raises(expected_error):
        queue.restart(key, {'id': 'unrelated' if fault == 'unauthorized' else 'staff'}, failed['updated_at'])
    current = queue.list_jobs('staff')['jobs'][0]
    assert current['stage'] == 7 and current['dispatch_id'] == str(dispatch)
    assert bool(reads) == (fault != 'unauthorized')
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s', (intake,))
        assert 'staff_full_restart' not in cur.fetchone()['data']


def test_clicked_attempt_clears_only_old_errors_once():
    from product_upload_jobs import Jobs
    jobs = Jobs()
    try:
        failed = ('desktop', 'upload', 'prepare')
        ready = ('desktop', 'upload', 'generate')
        jobs.jobs[failed] = {'state': 'Failed'}
        jobs.jobs[ready] = {'state': 'Ready'}
        jobs.begin_staff_attempt('upload', 'desktop', 'clicked-attempt')
        assert failed not in jobs.jobs and ready in jobs.jobs
        jobs.jobs[failed] = {'state': 'Failed'}
        jobs.begin_staff_attempt('upload', 'desktop', 'clicked-attempt')
        assert failed in jobs.jobs  # rerun/poll cannot retry this new failure
    finally:
        jobs.pool.shutdown(wait=False)


def test_manual_cancel_is_private_durable_and_releases_next_job(store):
    first, second = submit('staff', 'A'), submit('staff', 'B')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    before = next(j for j in queue.list_jobs('staff')['jobs'] if j['id'] == str(first))
    with pytest.raises(PermissionError):
        queue.cancel(first, {'id': 'unrelated'}, before['updated_at'])
    with pytest.raises(ValueError):
        queue.cancel(first, {'id': 'staff'}, '2000-01-01T00:00:00+00:00')
    stopped = queue.cancel(first, {'id': 'staff'}, before['updated_at'])
    assert stopped['cancelled'] and not stopped['cancellable'] and stopped['label'] == 'Cancelled'
    assert queue.cancel(first, {'id': 'staff'}, before['updated_at'])['cancelled']
    assert queue.worker_job(str(first), 'desktop') is None
    queue.advance(first, 'desktop', 5, 'Late old report')
    result = queue.tick(token, {'id': str(first), 'state': 'submitted'})
    assert result['stop'] == {'id': str(first)}
    assert result['job']['id'] == str(second)
    queue.advance(second, 'desktop', 6)
    done = next(j for j in queue.list_jobs('staff')['jobs'] if j['id'] == str(second))
    with pytest.raises(ValueError):
        queue.cancel(second, {'id':'staff'}, done['updated_at'])


def test_cancel_blocks_persisted_intake_writes_and_explicit_restart_clears_it(store):
    from product_upload_intake import Intakes
    key = submit('staff')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    intake = uuid4()
    with store() as conn, conn.cursor() as cur:
        cur.execute('''CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,actor_id text,
            mode text DEFAULT 'NEW',data jsonb,updated_at timestamptz DEFAULT now())''')
        cur.execute('INSERT INTO product_upload_intakes(id,actor_id,data) VALUES(%s,%s,%s::jsonb)',
                    (intake, 'desktop', json.dumps({'source':{'id':'id:original','rev':'A'}})))
    queue.advance(key, 'desktop', 1, intake=intake)
    before = queue.list_jobs('staff')['jobs'][0]
    stopped = queue.cancel(key, {'id':'staff'}, before['updated_at'])
    with pytest.raises(ValueError, match='cancelled'):
        with Intakes(store).locked(str(intake), 'desktop'):
            pytest.fail('Cancelled work must not acquire a writable intake')
    queue.restart(key, {'id':'staff'}, stopped['updated_at'])
    with Intakes(store).locked(str(intake), 'desktop') as (row, _):
        assert not row['data'].get('staff_upload_cancelled')


def test_stalled_room_header_points_to_original_chat_without_offering_replay():
    from datetime import datetime, timedelta, timezone
    row = dict(id=uuid4(), stage=5, title='Synthetic artwork', storefront='', chat_url=CHAT,
               updated_at=datetime.now(timezone.utc) - timedelta(minutes=11))
    for n, room in enumerate(('Man Cave', 'Office', 'Living Room'), 1):
        job = queue.display_job(dict(row, message=f'ChatGPT · {room} · one room at a time'))
        assert job['phase'] == 'stalled' and job['checkpoint'] == n
        assert job['label'] == f'{n}/3 {room} · open chat'
        assert job['chat_url'] == CHAT and not job['restartable']
        assert 'Do not resend' in job['detail']


def test_slow_submitted_upload_remains_pending_without_false_failure(store, monkeypatch):
    key = submit('staff')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    monkeypatch.setattr(queue, 'verify', lambda job: None)
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET stage=5,updated_at=now()-interval '11 minutes' WHERE id=%s", (key,))
    warning = queue.list_jobs('staff')['jobs'][0]
    assert warning['stalled'] and warning['cancellable'] and warning['stage'] == 5
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET updated_at=now()-interval '31 minutes' WHERE id=%s", (key,))
    expired = queue.list_jobs('staff')['jobs'][0]
    assert expired['stage'] == 5 and expired['stalled']
    assert 'Waiting for verified progress' in expired['label']
    assert not expired['restartable']
    result = queue.tick(token, {'id': str(key), 'state': 'submitted'})
    assert result['job']['stage'] == 5


def test_verification_failure_is_visible_and_does_not_extend_timeout(store, monkeypatch):
    key = submit('staff')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    queue.advance(key, 'desktop', 5)
    before = queue.list_jobs('staff')['jobs'][0]['updated_at']
    def unavailable(job):
        raise RuntimeError('synthetic provider failure')
    monkeypatch.setattr(queue, 'verify', unavailable)
    queue.tick(token, {})
    after = queue.list_jobs('staff')['jobs'][0]
    assert 'Could not verify' in after['detail'] and after['updated_at'] == before
    monkeypatch.setattr(queue, 'verify', lambda job: queue.advance(job['id'], 'desktop', 6))
    assert queue.tick(token, {'id':str(key), 'state':'blocked', 'reason':'late error'}) == {}
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 6


def test_shopify_approval_stays_on_same_attempt_until_verified(store, monkeypatch):
    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    queue.advance(key, 'desktop', 5, 'Three rooms generated · processing')
    monkeypatch.setattr('product_upload_room_stages.checkpoint',
                        lambda *_: dict(index=3, version=2, finish_submitted=True))
    monkeypatch.setattr('product_upload_shopify_transfer.recovery_status', lambda *_: None)
    checked = []
    monkeypatch.setattr(queue, 'verify', lambda job: checked.append(str(job['id'])))
    event = dict(id=str(key), state='submitted', approval_pending=True, chat_url=CHAT)
    def status():
        return queue.list_jobs('staff')['jobs'][0]
    queue.tick(token, dict(event, id=str(uuid4())))
    assert status()['label'].startswith('Three rooms generated')
    assert queue.tick(token, event)['job']['stage'] == 5
    wait = status()
    assert wait['chat_url'] == CHAT and not wait['restartable']
    assert wait['label'] == 'Approval needed · see chat'
    queue.tick(token, event)
    assert status()['updated_at'] == wait['updated_at']
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET updated_at=now()-interval '31 minutes' WHERE id=%s", (key,))
    queue.tick(token, {})
    assert status()['label'] == wait['label'] and not status()['stalled']
    queue.tick(token, dict(event, approval_pending=False))
    assert 'resumed' in status()['detail']
    legacy = dict(id=str(key), state='blocked', reason='ChatGPT reported an upload failure: APPROVAL', chat_url=CHAT)
    queue.tick(token, legacy)
    assert status()['label'] == wait['label'] and checked == [str(key)] * 6
    monkeypatch.setattr(queue, 'verify', lambda job: queue.advance(job['id'], 'desktop', 6))
    queue.tick(token, event)
    assert status()['stage'] == 6 and status()['dispatch_id'] == str(key)


def test_uncertain_handoff_releases_slot_without_republishing_or_losing_source(store):
    first = submit('staff', 'blocked')
    second = submit('staff', 'next')
    token = queue.pair({'id': 'desktop'})
    assert queue.tick(token, {})['job']['id'] == str(first)
    queue.advance(first, 'desktop', 4)
    event = dict(id=str(first), state='uncertain')
    queue.tick(token, event)
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_staff_jobs SET updated_at=now()-interval '31 minutes' WHERE id=%s", (first,))
    assert queue.tick(token, event) == {'stop': {'id': str(first)}}
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s', (first,))
        row = cur.fetchone()
        assert row['stage'] == 7
        assert 'Queue slot released' in row['message']
        assert row['source_id'] == 'id:original' and row['source_rev'] == 'blocked'
    assert queue.tick(token, {})['job']['id'] == str(second)
    assert queue.tick(token, event)['job']['id'] == str(second)  # Late old events cannot stop next job.


def test_completed_blocker_after_uncertain_send_releases_upload_slot(store):
    first = submit('staff', 'blocked')
    second = submit('staff', 'next')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    queue.advance(first, 'desktop', 4)
    result = queue.tick(token, dict(id=str(first), state='blocked',
                                  reason='ChatGPT reported an upload failure: MODERATION'))
    assert result == {'stop': {'id': str(first)}}
    assert queue.tick(token, {})['job']['id'] == str(second)


def test_uncertain_receipt_recovers_only_from_verified_published_package(store, monkeypatch):
    import product_upload_staff_mapping as mapping
    first = submit('staff')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    queue.advance(first, 'desktop', 4)
    ready = []
    monkeypatch.setattr(mapping, 'publication_ready', lambda connect, job: bool(ready))
    verified = []
    monkeypatch.setattr(queue, 'verify', lambda job: verified.append(job['id']))
    event = dict(id=str(first), state='uncertain')
    assert queue.tick(token, event)['job']['stage'] == 4
    assert not verified
    ready.append(True)
    assert queue.tick(token, event)['job']['stage'] == 5
    assert verified == [first]
    monkeypatch.setattr(queue, 'verify', lambda job: queue.advance(job['id'], 'desktop', 6, allowed=[5]))
    assert queue.tick(token, event) == {}
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 6


def test_full_reset_clears_ready_mockups_once_without_automatic_retries():
    from product_upload_jobs import Jobs
    jobs=Jobs()
    try:
        ready=('desktop','upload','generate')
        jobs.jobs[ready]={'state':'Ready'}
        jobs.begin_staff_attempt('upload','desktop','full-click',full=True)
        assert ready not in jobs.jobs
        jobs.jobs[ready]={'state':'Failed'}
        jobs.begin_staff_attempt('upload','desktop','full-click',full=True)
        assert ready in jobs.jobs
    finally:
        jobs.pool.shutdown(wait=False)


@pytest.mark.parametrize('stage', range(8))
def test_add_to_queue_replaces_attempt_and_rejects_old_reports(store, stage, monkeypatch):
    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    with store() as conn, conn.cursor() as cur:
        cur.execute('UPDATE product_upload_staff_jobs SET stage=%s,worker_actor=%s WHERE id=%s', (stage, 'desktop', key))
    queue.settings(False)
    assert submit('staff') == key
    row = queue.list_jobs('staff')['jobs'][0]
    assert row['stage'] == 0
    assert row['dispatch_id'] != str(key) if stage else row['dispatch_id'] == str(key)
    assert queue.settings()['enabled'] is False
    # Repeated clicks while waiting retain one delivery and queue position.
    assert submit('staff') == key
    assert queue.list_jobs('staff')['jobs'][0]['dispatch_id'] == row['dispatch_id']
    if stage:
        result = queue.tick(token, {'id': str(key), 'state': 'submitted'})
        assert result == {'stop': {'id': str(key)}}
        queue.advance(key, 'desktop', 7, 'Late old failure')
        assert queue.list_jobs('staff')['jobs'][0]['stage'] == 0


def test_cancel_uses_attempt_identity_despite_progress_and_rejects_retired_click(store):
    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    before = queue.list_jobs('staff')['jobs'][0]
    queue.advance(key, 'desktop', 2, 'New progress')
    assert queue.cancel(key, {'id':'staff'}, before['updated_at'], before['dispatch_id'])['cancelled']
    assert submit('staff') == key
    with pytest.raises(ValueError):
        queue.cancel(key, {'id':'staff'}, before['updated_at'], before['dispatch_id'])
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 0


def test_lightweight_desktop_heartbeat(store):
    assert queue.desktop_online() is False
    token = queue.pair({'id': 'desktop'})
    assert queue.desktop_online() is False
    queue.desktop_tick(token)
    assert queue.desktop_online() is True
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_desktop SET seen_at=now()-interval '96 seconds'")
    assert queue.desktop_online() is False


def test_upload_claims_survive_saturated_shared_poll_slots_and_report_real_polling(store):
    from companion_poll_transaction import connection

    key = submit('staff')
    token = queue.pair({'id': 'desktop'})
    # Other queues can report the desktop online without polling uploads.
    with store() as conn, conn.cursor() as cur:
        cur.execute('UPDATE product_upload_desktop SET seen_at=now()')
    status = queue.list_jobs('staff')
    assert status['online'] and not status['upload_polling']
    assert status['jobs'][0]['label'] == 'Upload connection retrying automatically'
    with connection(store), connection(store):
        claimed = queue.desktop_tick(token)
    assert str(claimed['id']) == str(key)
    assert queue.list_jobs('staff')['upload_polling']
    # An idle queued job must not be advertised as an offline desktop.
    second = submit('staff', 'second')
    waiting = next(j for j in queue.list_jobs('staff')['jobs'] if j['id'] == str(second))
    assert waiting['label'] == 'Queued · waiting for upload slot'
    queue.settings(False)
    waiting = next(j for j in queue.list_jobs('staff')['jobs'] if j['id'] == str(second))
    assert waiting['label'] == 'Queue paused'


def test_other_queue_heartbeat_lock_does_not_block_upload_claims_or_pause(store, monkeypatch):
    """Inject the observed desktop-row collision; other SQL runs in PostgreSQL."""
    first, second = submit('owner', 'lock-first'), submit('owner', 'lock-next')
    token = queue.pair({'id': 'desktop'})
    with store() as conn, conn.cursor() as cur:
        cur.execute("UPDATE product_upload_desktop SET seen_at=now()-interval '60 seconds'")
        cur.execute('SELECT seen_at FROM product_upload_desktop')
        before = cur.fetchone()['seen_at']
    skipped = []

    class BlockedCursor:
        def __init__(self, cursor): self.actual = cursor
        def __enter__(self): return self
        def __exit__(self, *args): return self.actual.__exit__(*args)
        def __getattr__(self, name): return getattr(self.actual, name)
        def execute(self, sql, args=()):
            if 'product_upload_desktop' in sql and 'SKIP LOCKED' in sql:
                # An unrelated transaction owns the row: the nonblocking pulse
                # updates zero rows while authentication remains a normal read.
                skipped.append(True)
                return
            if ('UPDATE product_upload_desktop' in sql or
                    ('product_upload_desktop' in sql and 'FOR UPDATE' in sql)):
                raise RuntimeError('55P03: shared desktop row is held by another queue')
            return self.actual.execute(sql, args)

    class BlockedConnection:
        def __enter__(self):
            self.actual = store()
            self.actual.__enter__()
            return self
        def __exit__(self, *args): return self.actual.__exit__(*args)
        def cursor(self): return BlockedCursor(self.actual.cursor())

    monkeypatch.setattr(queue, 'connect', BlockedConnection)
    assert queue.desktop_tick(token)['id'] == first
    assert queue.desktop_tick(token)['id'] == first  # Existing claim is reused.
    assert queue.settings(False) == {'enabled': False}
    queue.advance(first, 'desktop', 7, 'Fixture terminal state')
    assert queue.desktop_tick(token) is None
    assert queue.settings(True) == {'enabled': True}
    assert queue.desktop_tick(token)['id'] == second
    with pytest.raises(PermissionError):
        queue.desktop_tick('wrong-token')
    assert len(skipped) == 4
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT seen_at FROM product_upload_desktop')
        assert cur.fetchone()['seen_at'] == before
        cur.execute('SELECT count(*)::int AS active FROM product_upload_staff_jobs WHERE stage BETWEEN 1 AND 5')
        assert cur.fetchone()['active'] == 1
    assert queue.list_jobs('owner')['upload_polling'] is True


def test_publish_now_resumes_paused_uploads_and_claims_exact_request_once(store, monkeypatch):
    monkeypatch.setattr(queue, 'can_control_queues', lambda user: user['id'] == 'admin')
    token = queue.pair({'id': 'desktop'})
    queue.settings(False)
    key = queue.enqueue({'id':'admin'}, {'id':'id:publish','rev':'R1'}, 'Publish now', 'NBA', start=True)
    assert queue.settings() == {'enabled': True}
    assert queue.tick(token, {})['job']['id'] == str(key)
    assert queue.enqueue({'id':'admin'}, {'id':'id:publish','rev':'R1'}, 'Publish now', 'NBA', start=True) == key
    assert queue.tick(token, {})['job']['id'] != str(key)
    assert queue.worker_job(str(key), 'desktop') is None
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS n FROM product_upload_staff_jobs')
        assert cur.fetchone()['n'] == 1


def test_bulk_queue_and_nonadministrator_publish_preserve_admin_pause(store, monkeypatch):
    monkeypatch.setattr(queue, 'can_control_queues', lambda user: user['id'] == 'admin')
    token = queue.pair({'id':'desktop'})
    queue.settings(False)
    queue.enqueue({'id':'admin'}, {'id':'id:bulk','rev':'R1'}, 'Bulk request', 'NBA')
    key = queue.enqueue({'id':'staff'}, {'id':'id:staff','rev':'R1'}, 'Staff request', 'NBA', start=True)
    assert queue.settings() == {'enabled': False}
    assert queue.tick(token, {}) == {}
    assert queue.requested_status({'id':'staff'}, str(key))['job']['stage'] == 0


def test_publish_queue_resume_rolls_back_with_failed_request(store, monkeypatch):
    import design_publish_ad as ad
    monkeypatch.setattr(queue, 'can_control_queues', lambda user: True)
    monkeypatch.setattr(ad, 'check_request', lambda *args: ('NBA', 'AUS'))
    def unavailable(*args):
        raise RuntimeError('Synthetic request save failure')
    monkeypatch.setattr(ad, 'enqueue', unavailable)
    queue.settings(False)
    with pytest.raises(RuntimeError, match='Synthetic'):
        queue.enqueue({'id':'admin'}, {'id':'id:atomic','rev':'R1'}, 'Atomic request', 'NBA', ad_country='AUS', start=True)
    assert queue.settings() == {'enabled': False}
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS n FROM product_upload_staff_jobs')
        assert cur.fetchone()['n'] == 0


def test_requested_upload_status_is_private_and_survives_header_history_limit(store, monkeypatch):
    monkeypatch.setattr(queue, 'can_control_queues', lambda user: user['id'] == 'admin')
    key = submit('owner')
    for n in range(21):
        submit('owner', str(n))
    assert str(key) not in {job['id'] for job in queue.list_jobs('owner',display_only=True)['jobs']}
    assert queue.requested_status({'id':'owner'}, key)['job']['id'] == str(key)
    assert queue.requested_status({'id':'admin'}, key)['job']['id'] == str(key)
    with pytest.raises(PermissionError):
        queue.requested_status({'id':'other'}, key)


def test_requested_status_route_bypasses_warming_history_without_leaking_requests(store, monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import files_upload_api
    monkeypatch.setattr(queue, 'can_control_queues', lambda user: False)
    key = submit('owner')
    active = {'id':'owner'}
    monkeypatch.setattr(files_upload_api, '_request_user', lambda *args, **kwargs: dict(active))
    monkeypatch.setattr(queue, '_header_display', lambda _: dict(display_state='loading', jobs=[]))
    app = Starlette(routes=[Route('/api/staff-product-uploads/status',queue.status_route)])
    with TestClient(app) as client:
        query = dict(display='1',job_id=str(key))
        response = client.get('/api/staff-product-uploads/status',params=query)
        assert response.status_code == 200, response.text
        assert response.json()['display_state'] == 'ready'
        assert response.json()['jobs'][0]['id'] == str(key)
        assert response.json()['queues']['upload']['waiting'] is None
        active['id'] = 'other'
        assert client.get('/api/staff-product-uploads/status',params=query).status_code == 403
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT stage FROM product_upload_staff_jobs WHERE id=%s',(key,))
        assert cur.fetchone()['stage'] == 0  # Status reads never start or publish work.


def test_review_delete_stops_all_pending_revisions_but_keeps_completed_uploads(store, monkeypatch):
    monkeypatch.setattr('os_accounts.can_delete_files', lambda user: user['id'] == 'deleter')
    old, latest, done = (submit('owner', revision) for revision in ('old', 'latest', 'done'))
    token = queue.pair({'id': 'desktop'})
    queue.tick(token, {})
    with store() as conn, conn.cursor() as cur:
        cur.execute('UPDATE product_upload_staff_jobs SET stage=6 WHERE id=%s', (done,))
    with pytest.raises(PermissionError):
        queue.cancel_for_deletion({'id': 'id:original'}, {'id': 'unrelated'})
    queue.cancel_for_deletion({'id': 'id:original'}, {'id': 'deleter'})
    rows = {job['id']: job for job in queue.list_jobs('owner')['jobs']}
    assert rows[str(old)]['cancelled'] and rows[str(latest)]['cancelled']
    assert rows[str(done)]['stage'] == 6
    assert queue.tick(token, {}) == {}


def test_late_worker_failure_does_not_revive_cancelled_work():
    from threading import Event
    from product_upload_jobs import Jobs
    jobs = Jobs()
    started, release = Event(), Event()
    def work(progress):
        started.set()
        assert release.wait(5)
        raise ValueError('Old provider request failed after cancellation')
    try:
        jobs.begin_staff_attempt('intake', 'desktop', 'old')
        jobs.submit('intake', 'desktop', 'prepare', {}, work)
        assert started.wait(5)
        jobs.cancel('intake', 'desktop', attempt='old')
        release.set()
        jobs.jobs[('desktop','intake','prepare')]['future'].result(timeout=5)
        assert jobs.snapshot('intake', 'desktop', 'prepare')['state'] == 'Cancelled'
        jobs.begin_staff_attempt('intake', 'desktop', 'new', full=True)
        jobs.submit('intake', 'desktop', 'prepare', {}, lambda progress: 'ready')
        jobs.cancel('intake', 'desktop', attempt='old')
        jobs.jobs[('desktop','intake','prepare')]['future'].result(timeout=5)
        assert jobs.snapshot('intake', 'desktop', 'prepare')['state'] == 'Ready'
    finally:
        release.set()
        jobs.pool.shutdown(wait=True)


def test_requeue_resets_cancelled_intake_and_only_retires_local_work_after_commit(store, monkeypatch):
    import product_upload_jobs
    import design_publish_ad
    key = submit('staff')
    token = queue.pair({'id':'desktop'})
    queue.tick(token, {})
    intake = uuid4()
    data = dict(source={'id':'id:original','rev':'A'}, staff_upload_cancelled=str(key),
                product_gid='gid://shopify/Product/42', mockup_saves={'old':True})
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,data jsonb,updated_at timestamptz DEFAULT now())')
        cur.execute('INSERT INTO product_upload_intakes(id,data) VALUES(%s,%s::jsonb)', (intake,json.dumps(data)))
        cur.execute('UPDATE product_upload_staff_jobs SET stage=7,intake_id=%s WHERE id=%s', (intake,key))
    retired=[]
    monkeypatch.setattr(product_upload_jobs.JOBS,'begin_staff_attempt',lambda *args,**kwargs:retired.append((args,kwargs)))
    monkeypatch.setattr(design_publish_ad,'check_request',lambda *args:('NBA','AUS'))
    def fail(*args):
        raise ValueError('Synthetic ad queue unavailable')
    monkeypatch.setattr(design_publish_ad,'enqueue',fail)
    with pytest.raises(ValueError):
        queue.enqueue({'id':'staff'},{'id':'id:original','rev':'A'},'Design','NBA',ad_country='AUS')
    assert retired == []
    assert queue.list_jobs('staff')['jobs'][0]['stage'] == 7
    assert submit('staff') == key
    job=queue.list_jobs('staff')['jobs'][0]
    assert retired == [((str(intake),'desktop',job['dispatch_id']),{'full':True})]
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s',(intake,))
        saved=cur.fetchone()['data']
    assert not saved.get('staff_upload_cancelled')
    assert saved['product_gid'] == data['product_gid']
    assert saved['staff_full_restart'] == job['dispatch_id']
    assert 'mockup_saves' not in saved
    assert saved['staff_upload_restarts'][0]['retired_outputs']['mockup_saves'] == {'old':True}
