"""Device-signed recovery polling and admin-only incident history."""
import json
import logging
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from recovery_signals import LANES, candidate, enriched_ad_issue, observe, snapshot

PUBLIC_KEY = '819c4fb69548751071a542c8f591c024c7c8083afe608971ba7bf33bc77cf093'
STATE = 'recovery_fix:v1'
CONTROL = 'recovery_fix:enabled'
PATH = '/api/recovery-fix/poll'


def authenticate(headers, raw, now):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if headers.get('origin') or len(raw) > 4096:
        raise PermissionError()
    stamp = headers['x-recovery-time']
    if abs(int(stamp) - now * 1000) > 60000:
        raise PermissionError()
    Ed25519PublicKey.from_public_bytes(bytes.fromhex(PUBLIC_KEY)).verify(
        bytes.fromhex(headers['x-recovery-signature']), stamp.encode() + b'\n' + raw)
    return int(stamp)


def read(connect, *, runtime=None):
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT key,value FROM app_settings WHERE key IN (%s,%s)', (STATE, CONTROL))
        rows = {row['key']: row['value'] for row in cur.fetchall()}
        if runtime is not None:
            cur.execute("""SELECT value->>'version' AS version,value->>'build' AS build,
                    floor(extract(epoch from updated_at))::bigint AS seen
                FROM app_settings WHERE key='orders_companion_runtime'""")
            runtime.update(cur.fetchone() or {})
    return rows.get(STATE, {}), rows.get(CONTROL, True) is True


def resume(connect, watch):
    """Use only guarded existing operations. No generic restart or unpause."""
    from product_upload_staff_queue import can_control_queues, restart
    from auto_editions_repair import request
    from morning_design_queue import control
    from ads_companion_controls import action
    import os_accounts
    if watch['lane'] == 'orders':
        raise ValueError('Orders diagnostics cannot resume supplier actions.')
    job = watch['latest']
    key, stamp = job['id'], job['updated']
    if watch['lane'] == 'seo':
        from seo_recovery import resume_preflight
        if not job.get('recoverable') or job.get('state')!='failed':
            raise ValueError('SEO step requires review.')
        return resume_preflight(key,stamp)
    if watch['lane'] == 'editions':
        if job.get('technical_at'):
            from auto_editions_technical import Technical
            if not Technical(connect).retry(key, 'auto-editions-repair', recovery=job):
                raise ValueError('Verification changed or retry already consumed.')
            return
        options = {'reviewed_roles': True} if job.get('reviewed_roles') else {}
        request(connect, key, 'auto-editions-repair', watch['incident'], recovery_at=stamp, **options)
        return
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton')
        actor = cur.fetchone()['actor_id']
    user = (dict(id=actor, role=os_accounts.ROLE_ADMIN, is_active=True, page_permissions=[])
            if actor == 'legacy-master-admin' else os_accounts.DEFAULT_STORE.get_user(actor))
    if not can_control_queues(user):
        raise PermissionError()
    if watch['lane'] == 'design':
        control(key, user, stamp, 'recover', recovery=True)
    elif watch['lane'] == 'upload':
        restart(key, user, stamp, recovery=True)
    elif watch['lane'] == 'ads':
        action(user, key, 'play', recovery_at=stamp)


def ad_check(connect, value):
    """Authorize a local inspection only. Edge still owns the one-use Send permit."""
    try:
        state, enabled = read(connect)
        w = state.get('watches', {}).get('ads:' + value['upload']) or {}
        issue = value.get('last_cover_issue') or {}
        if (enabled and w.get('permit') and w['status'] == 'Verifying' and not w['held']
                and w['eligible'] and time.time() - w['seen'] < 100 and time.time() - w['finished'] < 900
                and w['sent']['step'] == value['cover_index'] == issue.get('index')
                and issue['state'] == 'attention' and not issue.get('draft_before_send') and not issue.get('inspected')
                and w['sent']['cover_issue']['since'] == issue['first_seen']):
            return w['incident']
    except Exception:
        logging.getLogger(__name__).warning('Ad checkpoint check unavailable')
    return None


def browser_idle(feeds):
    # A staged design awaiting revision review has no active Edge transfer.
    # Other approval states may still have an open editor or pending receipt.
    def busy(job):
        return (job['state'] in ('waiting', 'running') or
                job['state'] == 'review' and not job.get('staged_edit_hold'))
    return all(k in feeds and not feeds[k].get('unavailable') and not any(map(busy, feeds[k]['jobs']))
               for k in ('design', 'upload', 'ads', 'seo') if k != 'seo' or k in feeds)


def placement_idle(feeds, target):
    # A stalled upload holds the sole slot. Jobs waiting behind it cannot run.
    # Ignore only this exact ticket and its backlog when checking the other workers.
    upload = feeds['upload']
    if not (upload.get('online') and upload.get('enabled') and target.get('placement_stalled')
            and target['state'] == 'running' and target in upload['jobs']):
        return False
    # The split worker expires old chat contact at 30 minutes. A reload
    # disconnects content scripts, so reserve time for the final checks.
    try:
        age = time.time() - datetime.fromisoformat(target['updated']).timestamp()
    except (TypeError, ValueError, KeyError):
        return False
    if not 0 <= age < 28 * 60:
        return False
    others = [j for j in upload['jobs'] if j != target and j['state'] != 'waiting']
    return browser_idle(dict(feeds, upload=dict(upload, jobs=others)))


def add_self_test(state, feeds, body, now, revision, enabled):
    """An explicit, device-signed exercise. Never create a customer queue row."""
    from uuid import UUID
    request = body.get('self_test')
    case = state.get('self_test')
    if (enabled and not case and isinstance(request, dict) and body.get('ready') is True
            and not body.get('check') and not body.get('result') and revision
            and request.get('revision') == revision and request.get('failure') == 'premature_completion'
            and type(request.get('at')) is int and abs(now-request['at']) < 300):
        try:
            key = str(UUID(str(request.get('id'))))
        except ValueError:
            return
        if key == request['id'] and key != state.get('last_self_test'):
            state['last_self_test'] = key
            case = state['self_test'] = dict(id=key, started=now, revision=revision)
    if not case:
        return
    key = case['id']
    previous = state.get('watches', {}).get('exercise:' + key, {})
    if previous.get('status') in ('Needs attention', 'Verifying') or now-case['started'] > 7200:
        state.pop('self_test')
        if previous:
            state['watches'].pop('exercise:' + key)
            ok = (previous.get('status') == 'Verifying' and previous.get('commit') == revision
                  and previous.get('edge_invoked') is True)
            state.setdefault('history', []).insert(0, dict(previous, closed=now,
                status='Self-test verified in isolated Edge' if ok else 'Self-test incomplete'))
        return
    from recovery_signals import checkpoint
    job = checkpoint('exercise', dict(id=key, state='failed', stage='isolated_fixture',
        updated_at=datetime.fromtimestamp(case['started'], ZoneInfo('UTC')).isoformat(),
        detail='Verification failed', percent=99))
    job['evidence'] = ['Self-test: Edge transfer reported complete before its final receipt']
    feeds['exercise'] = dict(enabled=True, online=True, jobs=[job])


def reviewed_role_retry(connect, state, now):
    """One signed resume may wait for a prior lease. Never repeat a consumed handoff."""
    for watch in state['watches'].values():
        if watch['lane'] != 'editions' or not watch.get('role_resume'):
            continue
        job = watch['latest']
        if (watch.get('status') != 'Verifying' or watch.get('held') or watch['seen'] != now
                or not watch.get('eligible') or not job.get('reviewed_roles')
                or job['updated'] != watch['sent']['updated'] or job['id'] != watch['sent']['id']):
            watch.pop('role_resume')
            continue
        if job.get('lease_valid', True) or not watch.get('online'):
            continue
        from auto_editions_recovery import native_runtime, resize_fix_available
        with connect() as conn, conn.cursor() as cur:
            if not resize_fix_available(native_runtime(cur)):
                continue
        watch.pop('role_resume')
        return watch


def tick(connect, body, stamp, now):
    import companion_update
    target = body.get('edge_target')
    runtime = {} if companion_update.valid(target) else None
    state, enabled = read(connect, runtime=runtime) if runtime is not None else read(connect)
    last = state.get('stamp', 0)
    if stamp <= last:
        raise PermissionError()
    state.setdefault('started', now)
    state.update(stamp=stamp, checked=now, enabled=enabled, ready=body.get('ready') is True)
    tracked = {lane: [w['latest']['id'] for w in state.get('watches', {}).values()
                      if w['lane'] == lane and w.get('incident')] for lane in LANES}
    feeds = snapshot(connect, tracked)
    revision = os.environ.get('RENDER_GIT_COMMIT', '')
    add_self_test(state, feeds, body, now, revision, enabled)
    observe(state, feeds, now)
    # Pass only exact, signed-poll observations to the leased Orders worker.
    # This is not a Codex-issued retry permit or a supplier write instruction.
    state['psd_checks'] = []
    if enabled and body.get('order_diagnostics') is True:
        from orders_diagnostics import PSD_STEPS
        for w in state['watches'].values():
            job = w['latest']
            if (w['lane'] == 'orders' and w['seen'] == now and not w['held']
                    and ((job['state'] == 'failed' and 'Dropbox revision changed' in job['evidence'])
                         or (job['state'] == 'running' and job['stage'] in PSD_STEPS.values()))):
                state['psd_checks'].append(dict(unit=job['id'], observed=job['updated']))
                if len(state['psd_checks']) == 32:
                    break
    result = body.get('result') or {}
    retry = None
    wake_orders = False
    allowed = release_allowed = False
    placement = None
    busy = False
    for w in state['watches'].values():
        # A restored, already-live patch may need a single Edge-only continuation.
        # Keep this distinct from the pre-deploy check, with the same job guards.
        restored = (body.get('resume_edge') is True and not w.get('edge_rechecked')
                    and w.get('message') == 'Stopped during placement verification: CalledProcessError')
        resume_check = ((restored or (body.get('resume_placement') is True and not w.get('placement_rechecked')))
                        and body.get('check')
                        and w.get('status') == 'Needs attention' and body['check'] == w.get('incident')
                        and w['lane'] == 'upload' and w.get('sent', {}).get('placement_stalled')
                        and w.get('message', '').startswith('Stopped during placement verification:')
                        and not w.get('commit') and not w.get('retry')
                        and now - w['sent_at'] < 7200 and not result
                        and not any(x.get('status') == 'Diagnosing' for x in state['watches'].values()))
        if w.get('status') != 'Diagnosing' and not resume_check:
            continue
        current = (enabled and w['seen'] == now and not w['held']
                and w['latest']['id'] == w['sent']['id']
                and (not w['sent'].get('qa_group') or w['latest'].get('qa_group')==w['sent']['qa_group'])
                and w['latest']['dispatch'] == w['sent']['dispatch']
                and w['latest']['stage'] == w['sent']['stage']
                and w['latest'].get('review_warning') == w['sent'].get('review_warning')
                and w['latest']['state'] == w['sent']['state']
                and (w['latest'].get('cover_issue') == w['sent'].get('cover_issue')
                     or w['lane'] == 'ads' and enriched_ad_issue(w['sent'], w['latest']))
                and w['latest']['step'] == w['sent']['step']
                and w['latest'].get('reviewed_roles') == w['sent'].get('reviewed_roles')
                and w['latest'].get('technical_at') == w['sent'].get('technical_at')
                and w['latest'].get('repair_at') == w['sent'].get('repair_at')
                and (not w['sent'].get('placement_stalled') or
                     (w['latest'].get('placement_stalled') and w['latest']['updated'] == w['sent']['updated']))
                and w['latest']['percent'] == w['sent']['percent']
                and (w['latest']['evidence'] == w['sent']['evidence'] if w['lane'] == 'orders' else
                     w['latest']['state'] != 'failed' or w['latest']['updated'] == w['sent']['updated']))
        same = current and w['eligible']
        if resume_check:
            if not same:
                continue
            w.update(placement_rechecked=True, status='Diagnosing')
            if restored:
                w['edge_rechecked'] = True
        if body.get('check') == w['incident']:
            allowed = same
            if same and w['lane'] in ('orders','editions'):
                # Let the signed worker finish its launch check before the
                # scheduler advances this failure underneath it.
                w['diagnosis_checked'] = w['incident']
            if same and w['lane'] == 'upload' and w['sent'].get('placement_stalled'):
                placement = w['latest']
            # A wording change resets the stall timer. Once a patch is tested,
            # that timer alone must not veto an unchanged running checkpoint.
            # Resubmission, reload and recovery still require the stricter gate.
            release_allowed = same or (current and w['reason'] == 'No progress'
                                       and w['latest']['state'] == 'running'
                                       and not w['latest'].get('cover_issue')
                                       and w['latest']['posting'] == w['sent']['posting']
                                       and w['latest']['attempts'] == w['sent']['attempts']
                                       and w['latest']['recoverable'] == w['sent']['recoverable'])
            if w['sent'].get('review_warning'):
                # Diagnosis may run during the automatic retry budget. The
                # transfer owner alone controls retries, holds and files.
                release_allowed = False
            if w['lane'] == 'orders':
                release_allowed = bool(same and w.get('order_release') and revision
                                       and w['latest']['state'] == 'failed')
        if result.get('incident') == w['incident']:
            w.update(finished=now, message=str(result.get('message', ''))[:600],
                     commit=str(result.get('commit', ''))[:40], task=str(result.get('task', ''))[:32])
            ok = result.get('ok') is True and (not w['commit'] or revision == w['commit'])
            w['status'] = 'Verifying' if ok else 'Needs attention'
            w['release'] = str(result.get('release', ''))[:180]
            issue = w['sent'].get('cover_issue') or {}
            if (ok and same and w['lane'] == 'ads' and result.get('retry') is True
                    and issue.get('state') == 'attention' and not issue.get('draft')
                    and w['sent']['recoverable'] and w['sent']['step'] in (1, 2, 3)):
                w.update(permit=True, retry='Checking the original unsent Ads draft in Edge')
            if w['sent'].get('review_warning'):
                w.update(status='Needs attention', retry='Original delivery retained. No duplicate retry requested.')
            elif w['lane'] == 'orders':
                if ok and w.get('order_release') and w['commit'] and same:
                    wake_orders = 'Automatic retry scheduled' in w['latest']['evidence']
                    w.update(status='Verifying', retry='Live repair verified. Waiting for the next order checkpoint.')
                elif (ok and same and not w['commit'] and not result.get('retry')
                      and {'Saved inserts dialog close timeout','Before QA permit','Supplier original verified',
                           'Pre-permit retries exhausted (2/2)'}.issubset(w['latest']['evidence'])
                      and 'Insert close recheck used' not in w['latest']['evidence']):
                    # Diagnosis is informational. Only the regular paired poll can
                    # schedule the guarded full-batch QA readback.
                    w.update(status='Verifying', retry='Waiting for the updated Edge worker and unchanged draft checks.')
                elif 'Automatic retry scheduled' in w['latest']['evidence'] and same:
                    w.update(status='Needs attention', retry='Waiting for the supplier lookup. Automatic retry remains active.')
                else:
                    w.update(status='Needs human review', retry='Review the diagnosis and any local repair. No supplier actions.')
            elif w['lane'] == 'editions' and w['sent'].get('reviewed_roles'):
                if ok and same and result.get('retry') is True:
                    w.update(role_resume=True, retry='Waiting for lease expiry and matching idle Edition Companion.')
                else:
                    w.update(status='Needs attention', retry='Reviewed source handoff unconfirmed. No retry issued.')
            elif w['lane'] == 'editions' and 'Inspection before dispatch' in w['sent']['evidence']:
                # The scanner owns this retry. A Codex result is never an inspection permit.
                w.update(retry='Photoshop readiness and the existing inspection budget control recovery.')
            elif (w['lane']=='editions' and same and w['latest'].get('technical_at')
                    and (not w['commit'] or revision == w['commit'])):
                # The existing, independently fenced technical verifier may
                # recheck a retained package even when Codex found no code bug.
                # Never pass a generic PSD restart or a supplier action here.
                retry = w
            elif w['lane'] == 'exercise':
                w['edge_invoked'] = result.get('edge_invoked') is True
            elif w['latest'].get('room_contact_lost'):
                w.update(status='Needs attention', retry='Chat contact expired. No prompt replayed.')
            elif ok and same and w['latest']['state'] == 'failed' and result.get('retry') is True:
                if w['lane'] == 'design' and not w['latest']['recoverable']:
                    w.update(status='Needs attention', retry='Automatic delivery is unavailable for this design.')
                else:
                    retry = w
            if w['latest']['state'] == 'review':
                w['status'] = 'Needs human review'
        elif now - w['sent_at'] > 7200:
            w.update(status='Needs attention', message='Desktop acknowledgement overdue. Check the local receipt.')
        else:
            busy = True
    if enabled and not retry and not body.get('check'):
        retry = reviewed_role_retry(connect, state, now)
    dispatch = None
    # A long PSD diagnosis must not block Orders. Pair one non-publishing
    # Orders investigation with one other lane, never two release workers.
    active = [w for w in state['watches'].values() if w.get('status')=='Diagnosing']
    lanes = None
    if (busy and len(active)==1 and active[0]['lane'] in LANES
            and body.get('parallel_with') == active[0].get('incident') and body.get('parallel_with')
            and body.get('order_release') is False and not active[0].get('order_release')):
        lanes = set(LANES)-{'orders'} if active[0]['lane']=='orders' else {'orders'}
    if ((not busy and state['ready'] or lanes) and not result and not body.get('check')):
        w = candidate(state, now, orders=body.get('order_diagnostics') is True,
                      seo=body.get('seo_diagnostics') is True, allowed_lanes=lanes)
        if w:
            w.update(status='Diagnosing', sent_at=now, sent=w['latest'])
            if w['lane'] == 'orders':
                w['order_release'] = (body.get('order_release') is True and w['latest']['state']=='failed'
                    and w['latest']['stage'] != 'Product selection check'
                    and 'Status unavailable' not in w['latest']['evidence']
                    and 'Submission uncertain' not in w['latest']['evidence']
                    and 'Supplier reported failure' not in w['latest']['evidence'])
            if w['lane'] == 'exercise':
                w['probe_revision'] = state['self_test']['revision']
            dispatch = w
            if body.get('prompt_version') == 1 and w['lane']=='orders':
                # Use only known companion strings, never customer or provider text.
                from orders_diagnostics import INSERT_GUARDS
                failure = next((msg for msg,label in INSERT_GUARDS.items() if label in w['sent']['evidence']), None)
                if failure:
                    dispatch = dict(w, prompt_fields=dict(failure=failure))
            if body.get('prompt_version') == 1 and w['lane'] in ('editions','seo','design','ads','upload'):
                fields = feeds[w['lane']].get('display', {}).get(w['sent']['id'])
                if fields:
                    dispatch = dict(w, prompt_fields=fields)
    # A signed dispatch identifies a failure. Only the normal leased worker
    # decides whether the exact observed journal can safely be recovered.
    state['artwork_checks'] = []
    if enabled and body.get('order_diagnostics') is True:
        from orders_artwork_recovery import observations
        state['artwork_checks'] = observations(state, now)
    check_photoshop = enabled and any(
        w['lane'] == 'editions' and w.get('seen') == now and w.get('eligible')
        and 'Inspection before dispatch' in w['latest']['evidence']
        for w in state['watches'].values())
    if body.get('photoshop_probe') is True:
        state['photoshop_probe'] = True
        state['photoshop_ready_at'] = now if check_photoshop and body.get('photoshop_ready') is True else 0
    edge = companion_update.status(state, target, runtime, now) if runtime is not None else None
    needs_offer = edge and edge['status'] in ('Waiting for idle','Update unconfirmed') and target!=edge['running']
    idle = browser_idle(feeds)
    room_idle = bool(placement and placement_idle(feeds, placement))
    if (idle or room_idle) and (body.get('check') or needs_offer):
        from orders_companion_header import snapshot as orders
        extra = orders(connect)
        if (extra.get('unavailable') or extra.get('waiting') or
                any(j.get('state') in ('waiting', 'running') for j in extra.get('jobs', []))):
            idle = room_idle = False
    # Commit the one-shot claim before any launch or retry. Concurrent polls
    # cannot claim the same incident. A lost acknowledgement isn't a retry.
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
            ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()
            WHERE (app_settings.value->>'stamp')::bigint=%s RETURNING key""", (STATE, json.dumps(state), last))
        if not cur.fetchone():
            raise PermissionError()
        if edge:
            companion_update.publish(cur,edge,enabled and not dispatch and not retry
                and (idle or (room_idle and allowed and body.get('check'))),now)
    if wake_orders and read(connect)[1]:
        # Wake only the normal preparation scheduler. It owns admission,
        # supplier cooldowns and all write fences. No job reset or replay.
        try:
            from orders_reconciliation import wake_preparation
            wake_preparation(connect)
        except Exception:
            logging.getLogger(__name__).warning('Order wake deferred to normal scheduler')
    if retry and read(connect)[1]:
        try:
            resume(connect, retry)
            retry['retry'] = 'Saved checkpoint queued'
            if retry['latest'].get('technical_at'):
                retry['status'] = 'Verifying'
        except Exception:
            retry.update(status='Needs attention', retry='Could not safely resume the same checkpoint.')
            logging.getLogger(__name__).warning('Checkpoint resume declined for %s', retry['incident'])
        with connect() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE app_settings SET value=%s::jsonb WHERE key=%s
                AND (value->>'stamp')::bigint=%s""", (json.dumps(state), STATE, stamp))
    return dict(edge_update=edge or state.get('edge_update'), check_photoshop=check_photoshop, dispatch=dispatch, allowed=allowed, release_allowed=release_allowed,
                exercise=(state.get('self_test') or {}).get('id'),
                idle=idle, placement_idle=room_idle, revision=revision, enabled=enabled,
                lanes=state['lanes'], incidents=sum(bool(w.get('incident')) for w in state['watches'].values()))


async def poll(request):
    from starlette.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool
    from product_upload_staff_queue import connect
    headers = {'Cache-Control': 'no-store'}
    try:
        if not 0 < int(request.headers.get('content-length', 0)) <= 4096:
            raise ValueError()
        raw = await request.body()
        now = time.time()
        stamp = authenticate(request.headers, raw, now)
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError()
    except Exception:
        return JSONResponse({}, 403, headers=headers)
    try:
        value = await run_in_threadpool(tick, connect, body, stamp, int(now))
        return JSONResponse(value, headers=headers)
    except PermissionError:
        return JSONResponse({}, 409, headers=headers)
    except Exception:
        logging.getLogger(__name__).exception('Recovery monitor unavailable')
        return JSONResponse({}, 503, headers=headers)


ROUTES = ((PATH, poll, ('POST',)),)


def render_page(user):
    import streamlit as st
    import os_accounts
    from product_upload_staff_queue import connect
    if not os_accounts.can_access_page(user, 'Recovery & Fix'):
        st.error('Administrator access required.')
        return
    st.title('Recovery & Fix')
    st.caption('Monitoring ' + ', '.join(LANES.values()) + '. Supplier actions and approvals keep their existing checks.')

    def local(value):
        return datetime.fromtimestamp(value, ZoneInfo('Australia/Sydney')).strftime('%d %b · %H:%M:%S')

    @st.fragment(run_every=20)
    def panel():
        state, enabled = read(connect)
        checked = state.get('checked')
        if not checked or time.time() - checked > 90:
            st.warning('Desktop monitor offline. Keep the Windows account signed in.')
        elif not enabled:
            st.info('Automatic fixes paused. Monitoring continues.')
        elif not state.get('ready') and not any(w.get('status') == 'Diagnosing' for w in state['watches'].values()):
            st.warning('Codex is unavailable or finishing an earlier investigation.')
        else:
            st.success('Monitoring · last check ' + local(checked) + ' Sydney')
        edge = state.get('edge_update')
        if edge:
            active = edge['running'].split('+')[0] or 'unknown'
            target = edge['target'].split('+')[0]
            label = edge['status'] if time.time()-edge['seen'] < 95 else 'Waiting for heartbeat'
            st.caption(f'Edge Companion · running {active} · expected {target} · {label}')
        if st.button('Pause automatic fixes' if enabled else 'Resume automatic fixes', key='recovery-toggle'):
            with connect() as conn, conn.cursor() as cur:
                cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()""",
                            (CONTROL, json.dumps(not enabled)))
            st.rerun()
        for column, (key, name) in zip(st.columns(len(LANES)), LANES.items()):
            with column.container(border=True):
                st.markdown('**' + name + '**')
                st.write(state.get('lanes', {}).get(key, 'Awaiting first check'))
                count = sum(w['lane'] == key and bool(w.get('incident')) for w in state.get('watches', {}).values())
                st.caption(f'{count} open')
        for heading, items in [('Open incidents', [w for w in state.get('watches', {}).values() if w.get('incident')]),
                               ('Recent outcomes', state.get('history', []))]:
            st.subheader(heading)
            if not items:
                st.caption('No incidents to display.')
            for w in sorted(items, key=lambda w: w.get('closed', w['opened']), reverse=True):
                job = w['latest']
                with st.expander(f"{LANES.get(w['lane'], 'Isolated self-test')} · {w['status']} · {w['reason']} · {local(w['opened'])}"):
                    st.text(job['id'])
                    st.caption('Last checkpoint · ' + job['updated'])
                    if job.get('cover_issue'):
                        st.text(f"Message {job['cover_issue']['message']}/4 · {job['cover_issue']['state']}")
                        if job['cover_issue'].get('cause'):
                            st.caption('Edge reported ' + job['cover_issue']['cause'].replace('_', ' '))
                    if job['evidence']:
                        st.text(' / '.join(job['evidence']))
                    if w.get('held'):
                        st.caption('On hold · waiting for an eligible checkpoint')
                    for entry in w['trail']:
                        st.text(f"{local(entry['time'])}   {entry['state']} · {entry['stage']}   " +
                                (f"{entry['percent']}%   " if entry['percent'] else '') +
                                ' / '.join(entry['terms']))
                    for field in ('message', 'release', 'retry', 'task', 'commit'):
                        if w.get(field):
                            st.text(w[field])
                    if w.get('closed'):
                        st.caption('Closed ' + local(w['closed']))
    panel()
