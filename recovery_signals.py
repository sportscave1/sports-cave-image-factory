"""Bounded read-only checkpoints for the independent Windows recovery monitor."""
import logging
import re
from datetime import datetime

LANES = dict(design='Designs', upload='Uploads', ads='Ads', editions='Auto Editions', orders='Orders', seo='SEO')
# Durable checkpoints use only fixed technical terms. Display fields for a
# single signed dispatch are kept separate from detection and retry state.
TERMS = (
    'moderation', 'policy rejection', 'safety rejection', 'sign in', 'signed out',
    'approval needed', 'approved photo needed', 'source psd needs review', 'manual review',
    'uncertain', 'no prompt was sent', 'timed out', 'timeout', 'rate limit', 'cooldown',
    'connection', 'offline', 'edge', 'window', 'composer', 'chatgpt', 'conversation',
    'shopify', 'dropbox', 'photoshop', 'psd', 'mapping', 'metadata', 'upload', 'download',
    'verification', 'lease expired', 'attachment', 'catalogue', 'posting', 'receipt',
    'colour', 'font', 'layer', 'missing', 'blocked', 'failed', 'error', 'stopped',
    'automatic retries paused', 'next check from', 'retry scheduled', 'recovering',
    'needs attention', 'no transfer progress', 'update needed', 'needs help', 'retrying',
    'permission', 'authentication', 'quota', 'destination conflict', 'not found',
    'preparing', 'transferring', 'generating', 'validating', 'publishing', 'verifying',
    'stalled', 'waiting for confirmed submission', 'handoff remains unconfirmed', 'content policy', 'approval required', 'sign-in', 'paused by user',
    'repair', 'reconciliation', 'technical', 'replacement', 'rejected', 'invalid',
)
HUMAN = set(TERMS[:9]) | {'permission', 'authentication', 'content policy', 'approval required',
                          'sign-in', 'paused by user', 'handoff remains unconfirmed'}
ERROR = {'stalled', 'needs attention', 'blocked', 'error', 'failed', 'stopped', 'automatic retries paused', 'needs help',
         'no transfer progress', 'update needed', 'timed out', 'timeout', 'lease expired'}


DESIGN_TIMEOUT = 'verified final Review delivery did not arrive'


def busy_inspection(reason):
    return bool(re.fullmatch(
        r'Photoshop inspection failed: Photoshop is busy before script dispatch '
        r'\(HRESULT 0x80010(?:001|10A)\)', reason or ''))


def checkpoint(lane, job):
    text = (str(job.get('label') or '') + ' ' + str(job.get('detail') or '')).lower()
    terms = [term for term in TERMS if term in text]
    markers = ('ChatGPT project readiness timed out', 'Shopify published', 'ChatGPT reported an upload failure',
               'No verified progress', 'Technical verification pending', 'Automatic recovery scheduled',
               'Automatic retries paused for inspection', 'Could not confirm', 'Original PSD mapped',
               'Failed to fetch', 'Missing source ICC', 'Recovered existing conversation',
               'review metadata', 'Queue paused', 'Waiting for Meta catalogue', 'waiting for live publication')
    evidence = [m for m in markers if m.lower() in text]
    warning = None
    if lane == 'design':
        from design_delivery_upload import PHOTO_UNAVAILABLE, REVIEW_WARNINGS
        if job.get('stage') == 5 and job.get('review_warning') in REVIEW_WARNINGS:
            warning = REVIEW_WARNINGS[job['review_warning']]
        evidence.extend(m for m in (DESIGN_TIMEOUT, 'Waiting for the job ZIP', PHOTO_UNAVAILABLE)
                        if m.lower() in text)
    if lane == 'orders':
        evidence = job.get('order_evidence', [])
    elif lane == 'editions':
        from orders_diagnostics import evidence as fixed_evidence
        existing = fixed_evidence(text)
        evidence.extend(existing)
        if job['state'] == 'failed' and (not existing or busy_inspection(job.get('detail'))):
            from worker_diagnostics import explain
            code = explain(job.get('detail'))['code']
            if code != 'CAUSE_UNDETERMINED':
                evidence.append(code)
            if busy_inspection(job.get('detail')):
                evidence.append('Inspection before dispatch')
        if job.get('technical_at'):
            evidence.append('Retained package verification exhausted')
    # Transfer byte counts such as 403,525 are not HTTP responses.
    terms.extend(re.findall(r'\b(?:http(?:/\d(?:\.\d)?)?|status(?: code)?)\s*[:=]?\s*([45]\d\d)\b', text)[:3])
    terms.extend(re.findall(r'\b[a-z]+error\b', text)[:3])
    # Keep only recognised exception names, never arbitrary alphanumeric strings.
    terms = [t for t in terms if t in TERMS or t.isdigit() or t in (
        'timeouterror', 'valueerror', 'connectionerror', 'typeerror', 'keyerror', 'oserror')]
    identity = str(job['id'])
    pattern = dict(editions=r'gid://shopify/Product/\d+', orders=r'[1-9][0-9]{0,18}', seo=r'[a-f0-9]{32}').get(lane, r'[a-f0-9-]{36}')
    if not re.fullmatch(pattern, identity):
        raise ValueError('Unexpected job identity')
    state = job['state']
    # The restored package is complete. The separate Shopify handoff has
    # neither an active browser operation nor a permit to send anything.
    room_ready = (lane == 'upload' and state == 'failed' and job.get('stage') == 7
                  and job.get('room_ready') is True and job.get('shopify_resumable') is True)
    if room_ready:
        state = 'pending'
        evidence.append('Living Room recovered · 8/8 WebPs verified · Shopify pending')
    placement = (lane == 'upload' and state == 'running' and job.get('stage') == 5
                 and job.get('placement_stalled') and job.get('checkpoint') in (1, 2, 3))
    if placement:
        evidence.append('Empty-frame placement unverified for 10+ minutes')
    contact_lost = (lane == 'upload' and state == 'failed' and job.get('stage') == 7 and
                    str(job.get('detail') or '').startswith('Room generation lost contact with the upload chat for too long.'))
    if contact_lost:
        evidence.append('Room chat contact expired before verification')
    if lane == 'design' and job.get('edit_hold'):
        evidence.append('Staged edit held for final revision verification')
        state = 'review' if state not in ('complete', 'pending', 'cancelled') else state
    if state not in ('complete', 'cancelled', 'pending') and (HUMAN.intersection(terms) or job.get('manual')):
        state = 'review'
    if state not in ('running', 'failed'):
        warning = None
    if warning:
        evidence.append(warning)
    if state == 'waiting' and job.get('dependency'):
        state = 'dependency'
    issue = job.get('cover_issue') if lane == 'ads' and state == 'running' else None
    return dict(id=identity, state=state,
                **(dict(qa_group=job['qa_group']) if lane=='orders' and job.get('qa_group') else {}),
                **(dict(reviewed_roles=True, lease_valid=job.get('lease_valid', True))
                   if lane == 'editions' and job.get('reviewed_roles') and state == 'failed'
                   and 'PLAQUE_AMBIGUOUS' in evidence else {}),
                **(dict(review_warning=warning) if warning else {}),
                **(dict(technical_at=job['technical_at'],repair_at=job['repair_at'])
                   if lane=='editions' and job.get('technical_at') else {}), observed_failure=job.get('observed_failure'), stage=job.get('stage', state), cover_issue=issue,
                room_ready=room_ready,
                room_contact_lost=bool(contact_lost and state == 'failed'),
                placement_stalled=bool(placement and state == 'running'),
                staged_edit_hold=bool(lane == 'design' and job.get('edit_hold') and job.get('stage') == 5),
                updated=job['updated_at'], evidence=evidence, terms=terms, error=bool(ERROR.intersection(terms) or job.get('blocked')),
                percent=job.get('percent', 0), step=job.get('checkpoint'), attempts=job.get('attempts') or 0,
                due=job.get('due') or 0, recoverable=state != 'review' and not warning and bool(job.get('can_recover') or job.get('resumable')),
                posting=bool(job.get('posting_id')), dispatch=job.get('dispatch_id'))


def desktop(connect, lane, ids):
    from companion_read_connection import read_connection
    import product_upload_staff_queue as uploads
    import morning_design_queue as designs
    import design_delivery_upload as delivery
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("SELECT seen_at > now()-interval '95 seconds' AS online FROM product_upload_desktop WHERE singleton")
        online = bool((cur.fetchone() or {}).get('online'))
        if lane == 'upload':
            enabled = uploads._enabled(cur)
            cur.execute("""SELECT id, dispatch_id, stage, updated_at, message, source_rev, storefront,
                intake_id, '' AS title, EXISTS(SELECT 1 FROM app_settings
                WHERE key=%s || coalesce(j.dispatch_id,j.id)::text) AS stopped
                FROM product_upload_staff_jobs j
                ORDER BY (id::text=ANY(%s::text[])) DESC, (stage BETWEEN 1 AND 5) DESC,
                updated_at DESC LIMIT 80""", (uploads.CANCEL_KEY, ids))
            jobs = []
            for row in cur.fetchall():
                job = uploads.public(row)
                stage = row['stage']
                job['state'] = ('cancelled' if row['stopped'] or job['cancelled'] else 'complete' if stage == 6
                                else 'failed' if stage == 7 else 'waiting' if not stage else 'running')
                jobs.append(job)
        else:
            cur.execute("SELECT enabled FROM morning_design_control WHERE singleton")
            enabled = bool((cur.fetchone() or {}).get('enabled'))
            cur.execute(r"""SELECT id, stage, updated_at, message, section, file_path, file_id, file_rev,
                chat_url, CASE WHEN section='edit' AND strpos(prompt,'SC_REVIEW_EDIT_V1')>0
                AND strpos(prompt,'SC_REVIEW_EXPORT_V1')>0 THEN 'SC_REVIEW_EDIT_V1 SC_REVIEW_EXPORT_V1'
                ELSE left(prompt,64) END AS prompt,
                nullif(split_part(split_part(prompt,E'\nQueue output receipt: ',2),E'\n',1),'') AS display_output
                FROM morning_design_jobs ORDER BY (id::text=ANY(%s::text[])) DESC,
                (stage BETWEEN 1 AND 3) DESC, updated_at DESC LIMIT 80""", (ids,))
            rows = cur.fetchall()
            progress = delivery.diagnostics(cur, rows)
            jobs = []
            for row in rows:
                stage, message = row['stage'], row['message']
                transfer = progress.get(str(row['id']), {})
                state = ('cancelled' if message.startswith(designs.CANCELLED)
                         else 'pending' if message.startswith('Moved to pending by user.')
                         else 'complete' if stage == 4 or stage == 5 and row['file_path']
                         else 'waiting' if not stage else 'running' if stage < 4 or transfer.get('label') else 'failed')
                jobs.append(dict(id=row['id'], stage=stage, state=state, updated_at=row['updated_at'].isoformat(),
                                 detail=message + ' ' + transfer.get('detail', ''), label=transfer.get('label') or designs.LABELS[stage],
                                 dispatch_id=(row['display_output'] if re.fullmatch(
                                     r'[a-f0-9-]{36}', row.get('display_output') or '') else None),
                                 review_warning=transfer.get('review_warning'),
                                 attempts=transfer.get('checks', 0),
                                 percent=transfer.get('percent', 0),
                                 edit_hold=row['section'] == 'edit' and transfer.get('edit_hold'),
                                 can_recover=stage == 5 and row['section'] != 'edit' and delivery.eligible(row)))
    return dict(online=online, enabled=enabled, jobs=jobs)


def snapshot(connect, tracked):
    import auto_editions_header
    import design_publish_ad
    result = {}
    editions = None
    for lane in LANES:
        ids = tracked.get(lane, [])[:32]
        try:
            if lane == 'seo':
                from seo_recovery import recovery_feed
                source = recovery_feed(connect, ids)
            elif lane == 'orders':
                from orders_diagnostics import feed
                source = feed(connect, ids, editions=editions)
            elif lane == 'editions':
                source = editions = auto_editions_header.snapshot(connect, recovery_ids=ids)
            elif lane == 'ads':
                source = design_publish_ad.dashboard(recovery_ids=ids)
                for job in source['jobs']:
                    stage = job['stage']
                    job['state'] = stage if stage in ('waiting', 'cancelled', 'failed', 'complete') else 'running'
            else:
                source = desktop(connect, lane, ids)
            if source.get('unavailable'):
                raise RuntimeError('Unavailable')
            result[lane] = dict(enabled=source['enabled'], online=source['online'],
                                jobs=[checkpoint(lane, j) for j in source['jobs']])
            if lane in ('editions','seo','upload','design','ads'):
                from auto_editions_repair import prompt_fields
                result[lane]['display'] = {
                    str(j['id']): prompt_fields(j.get('title') if lane in ('editions','seo') else '',
                        j.get('failure') or (j.get('detail') if lane!='editions' else None),
                        j.get('label') or 'Needs attention')
                    for j in source['jobs'] if j['state'] in ('failed', 'running', 'waiting')
                }
        except Exception:
            logging.getLogger(__name__).warning('Recovery feed unavailable for %s', lane, exc_info=True)
            result[lane] = dict(unavailable=True)
    return result


def enriched_ad_issue(sent, latest):
    """Edge may add a failure category one poll after a server upgrade."""
    old, new = sent.get('cover_issue') or {}, latest.get('cover_issue') or {}
    return (old.get('state') == 'attention' and not old.get('draft') and not old.get('cause')
            and new.get('cause') in ('attachment', 'send_disabled', 'permit_declined', 'destination', 'before_permit')
            and dict(old, cause=new['cause']) == new and sent['recoverable'] and latest['recoverable']
            and not latest['posting'] and not sent['posting'] and latest['step'] in (1, 2, 3)
            and all(sent[k] == latest[k] for k in ('id', 'state', 'stage', 'step', 'percent', 'dispatch')))


def observe(state, feeds, now):
    """Advance only on confirmed observations. Repeated heartbeats aren't progress."""
    watches = state.setdefault('watches', {})
    history = state.setdefault('history', [])
    state['lanes'] = {}
    for lane, feed in feeds.items():
        if feed.get('unavailable'):
            state['lanes'][lane] = 'Status unavailable'
            continue
        jobs = feed['jobs']
        active = any(j['state'] == 'running' for j in jobs)
        waiting = [j for j in jobs if j['state'] == 'waiting' and j['due'] <= now]
        summary = ('Paused by operator' if not feed['enabled'] else 'Offline' if not feed['online']
                   else 'In progress' if active else 'Waiting' if waiting else 'Idle')
        found = set()
        for job in jobs:
            key = lane + ':' + job['id']
            found.add(key)
            current = job['state']
            watch = watches.get(key)
            if watch and job['dispatch'] and watch['latest']['dispatch'] != job['dispatch']:
                if watch.get('incident'):
                    history.insert(0, dict(watch, status='Superseded by a new attempt', closed=now))
                watches.pop(key)
                watch = None
            if current in ('complete', 'cancelled', 'pending'):
                if watch and watch.get('incident'):
                    outcome = dict(watch, status={'complete':'Verified complete', 'cancelled':'Cancelled',
                                                  'pending':'Deferred'}[current], closed=now, latest=job)
                    if job.get('room_ready'):
                        outcome.update(status='Images recovered', held=False, eligible=False,
                                       message='All eight WebPs verified. Resume Shopify from Uploads.',
                                       retry='Original upload retained. No new generation or publication.')
                    history.insert(0, outcome)
                if job.get('room_ready') and summary == 'Idle':
                    summary = 'Images ready · Shopify pending'
                watches.pop(key, None)
                continue
            # Keep a single diagnosis across changing retry clocks. Retire it
            # on actual progress, a different failure, or an operator retry.
            if lane == 'design' and watch and watch.get('incident'):
                original = watch.get('original') or {}
                if (original.get('review_warning') or job.get('review_warning')) and (
                        original.get('review_warning') != job.get('review_warning')
                        or original.get('updated') != job['updated']):
                    history.insert(0, dict(watch, status='Review checkpoint changed', closed=now))
                    watches.pop(key)
                    watch = None
            if current == 'review' and feed['enabled'] and (watch or
                    datetime.fromisoformat(job.get('observed_failure') or job['updated']).timestamp() >= state['started'] - 600):
                summary = 'Needs human review'
            # Only time the front of a waiting queue when a slot should be free.
            held = (not feed['enabled'] or current in ('review', 'dependency') or
                    current == 'waiting' and (active or job['due'] > now or job != waiting[0]))
            if not watch and (held or current == 'failed' and
                    datetime.fromisoformat(job.get('observed_failure') or job['updated']).timestamp() < state['started'] - 600):
                continue
            if not watch:
                watch = watches[key] = dict(lane=lane, since=now, trail=[])
            previous = watch.get('latest', {})
            new_qa = bool(previous.get('qa_group') and job.get('qa_group') and previous['qa_group']!=job['qa_group'])
            change = new_qa or any(job.get(k) != previous.get(k) for k in
                         ('stage', 'state', 'percent', 'step', 'dispatch', 'terms', 'evidence'))
            if change:
                watch['since'] = now
                watch['trail'] = (watch['trail'] + [dict(time=now, stage=job['stage'], state=current,
                                                        percent=job['percent'], terms=job['terms'])])[-6:]
            watch.update(latest=job, seen=now, eligible=False, held=held,
                         online=feed['online'], waiting=len(waiting))
            if held:
                if current == 'review' and watch.get('incident') and watch.get('status') != 'Diagnosing':
                    watch['status'] = 'Needs human review'
                watch['since'] = now
                continue
            # A new, reviewed PSD match can resolve a previously blocked diagnosis.
            # Consume that evidence once. Do not replay an uncertain launch or retry.
            if (lane == 'editions' and job.get('reviewed_roles') and watch.get('status') == 'Needs attention'
                    and watch.get('finished') and not any(watch.get(k) for k in ('retry', 'commit', 'permit'))
                    and watch.get('sent', {}).get('updated') == job['updated'] and not watch['sent'].get('reviewed_roles')
                    and 'PLAQUE_AMBIGUOUS' in watch['sent']['evidence']):
                history.insert(0, dict(watch, status='Reviewed plaque evidence available', closed=now))
                watch = watches[key] = dict(lane=lane, since=now, trail=watch['trail'], latest=job, seen=now,
                                            eligible=False, held=False, online=feed['online'], waiting=len(waiting))
            if lane == 'editions' and watch.get('sent') and current in ('running','waiting'):
                watch['edition_advanced'] = True
            # A later failed verification supersedes an old offline/stall
            # diagnosis. A heartbeat alone never constitutes new evidence.
            if (lane == 'editions' and current == 'failed' and watch.get('incident')
                    and watch.get('status') in ('Needs attention','Verifying','Needs human review')
                    and ((watch.get('sent') or {}).get('state') in ('running','waiting')
                         or job.get('technical_at') and job['technical_at'] != (watch.get('sent') or {}).get('technical_at')
                           or (watch.get('sent') and job['updated'] != watch['sent']['updated']
                               and (watch.get('edition_advanced') or job['evidence'] != watch['sent']['evidence'])))):
                history.insert(0, dict(watch, status='Verification failed after earlier diagnosis', closed=now))
                watch = watches[key] = dict(lane=lane,since=now,trail=watch['trail'],latest=job,seen=now,
                    eligible=False,held=False,online=feed['online'],waiting=len(waiting))
            if (lane == 'orders' and watch.get('incident') and watch.get('status') != 'Diagnosing'
                    and (change and current == 'running' or current == 'failed' and change
                         and watch.get('status') in ('Needs attention','Verifying'))):
                history.insert(0, dict(watch, status='Order checkpoint changed', closed=now))
                watch = watches[key] = dict(lane=lane, since=now, trail=watch['trail'], latest=job,
                    seen=now, eligible=False, held=False, online=feed['online'], waiting=len(waiting))
            if (lane == 'orders' and not new_qa and watch.get('status') == 'Needs human review'
                    and all(job.get(k) == watch.get('sent', {}).get(k) for k in ('stage','evidence'))):
                # Heartbeats or repeated writes of one failure must not relaunch Codex.
                summary = 'Needs human review'
                continue
            if watch.get('status') == 'Needs human review' and (lane == 'orders' or
                    job['updated'] != watch.get('sent', watch['original'])['updated']):
                history.insert(0, dict(watch, status='Review released', closed=now))
                watch = watches[key] = dict(lane=lane, since=now, trail=watch['trail'], latest=job, seen=now,
                                            eligible=False, held=False, online=feed['online'], waiting=len(waiting))
            elapsed = now - watch['since']
            reason = None
            if job.get('review_warning'):
                reason = job['review_warning']
                summary = 'Needs attention'
            elif job.get('placement_stalled'):
                reason = f"Room {job['step']}/3 placement stalled"
                summary = 'Needs attention'
            elif job.get('cover_issue'):
                # Ads has already waited 180s and verified the stage and saved conversation.
                reason = f"Message {job['cover_issue']['message']}/4 stalled"
            elif current == 'failed':
                if lane in ('orders','editions','design','seo'):
                    summary = 'Needs attention'
                if lane == 'upload' and (watch.get('incident') or job.get('room_contact_lost')):
                    summary = 'Needs attention'
                # The late ZIP poll is independent of diagnosis. It cannot undo
                # a terminal watchdog failure, even when its countdown changes.
                delivery_timeout = (lane == 'design' and job['stage'] == 5
                                    and DESIGN_TIMEOUT in job['evidence'])
                if delivery_timeout or 'next check from' not in job['terms'] or elapsed >= 900:
                    reason = 'Room chat contact lost' if job.get('room_contact_lost') else 'Failed'
            elif job['attempts'] >= 4 and elapsed >= 60:
                reason = 'Repeated recovery'
            elif not feed['online'] and elapsed >= 90:
                reason = 'Desktop offline'
            elif job['error'] and elapsed >= 60:
                reason = 'Blocked'
            elif elapsed >= (180 if current == 'waiting' else
                             dict(upload=600, design=1200, ads=1200, editions=1800, orders=1800, seo=1200)[lane]):
                reason = 'No progress'
            if reason:
                # Only re-open an old controller's explicit pre-launch refusal.
                # New evidence is consumed once. An ambiguous launch stays held.
                enriched = (lane == 'ads' and watch.get('status') == 'Needs attention'
                            and watch.get('message', '').startswith('Stopped: The original checkpoint changed')
                            and not watch.get('permit') and not watch.get('commit')
                            and enriched_ad_issue(watch.get('sent', {}), job))
                # A legacy diagnosis could only see 93%. Re-open once when a specific
                # placement times out after an explicit pre-push stop. Never replay a send.
                sent = watch.get('sent') or {}
                # Recover one proven pre-launch refusal on the same failed
                # attempt. Never replay an ambiguous launch or a completed run.
                if (lane == 'design' and current == 'failed' and job['stage'] == 5
                        and DESIGN_TIMEOUT in job['evidence'] and not watch.get('design_rechecked')
                        and watch.get('status') == 'Needs attention'
                        and watch.get('message', '').startswith('Stopped: The original checkpoint changed')
                        and watch.get('release') == 'Stopped during checkpoint verification.'
                        and not any(watch.get(k) for k in ('permit','commit','retry'))
                        and all(sent.get(k) == job[k] for k in
                                ('id','dispatch','updated','stage','state','percent','step','recoverable'))):
                    history.insert(0, dict(watch, status='Design diagnosis stopped before launch', closed=now))
                    watch = watches[key] = dict(lane=lane, since=now, trail=watch['trail'], latest=job,
                        seen=now, held=False, online=feed['online'], waiting=len(waiting), design_rechecked=True)
                # A hard failure is new evidence even when the patch was acknowledged.
                # Retire the stall once. Never reopen a diagnosis of that same failure.
                if (lane == 'upload' and current == 'failed' and job.get('stage') == 7
                        and sent.get('placement_stalled') and sent.get('state') == 'running'
                        and job['dispatch'] and job['dispatch'] == sent.get('dispatch')
                        and watch.get('status') in ('Verifying', 'Needs attention')):
                    history.insert(0, dict(watch, status='Upload failed after stall', closed=now))
                    watch = watches[key] = dict(lane=lane, since=now, trail=watch['trail'], latest=job,
                        seen=now, held=False, online=feed['online'], waiting=len(waiting),
                        previous_room=sent['step'], placement_released=bool(watch.get('commit')))
                    sent = {}
                room = (job.get('placement_stalled') and watch.get('status') == 'Needs attention'
                        and not watch.get('commit') and not watch.get('retry')
                        and sent.get('dispatch') == job['dispatch'] and sent.get('stage') == 5
                        and (not sent.get('placement_stalled') or job['step'] > sent['step'])
                        and watch.get('message', '').startswith(('Stopped: Job or production changed.',
                                                                  'Stopped: Main changed.')))
                if room or enriched or (job.get('cover_issue') and watch.get('sent') and watch['sent'].get('cover_issue')
                        and job['step'] > watch['sent']['step'] and watch.get('status') != 'Diagnosing'):
                    history.insert(0, dict(watch, status='Room stall identified' if room else
                                           'Edge evidence received' if enriched else 'Message advanced', closed=now))
                    for field in ('incident','sent','sent_at','finished','message','commit','task','retry','permit'):
                        watch.pop(field, None)
                watch['eligible'] = True
                if not watch.get('incident'):
                    from uuid import uuid4
                    watch.update(incident=str(uuid4()), reason=reason, opened=now, original=job, status='Queued')
            if watch.get('status') == 'Verifying' and now - watch['finished'] > 3600:
                watch['status'] = 'Needs attention'
        for key, watch in list(watches.items()):
            if watch['lane'] == lane and key not in found:
                if watch.get('incident'):
                    watch.update(eligible=False, held=True)
                    if now - watch['seen'] > 3600:
                        history.insert(0, dict(watch, status='Receipt unavailable', closed=now))
                        del watches[key]
                else:
                    del watches[key]
        state['lanes'][lane] = summary
    del history[20:]


def candidate(state, now, *, orders=True, seo=True, allowed_lanes=None):
    if not state.get('enabled', True):
        return None
    # One pre-permit draft receipt has one owner even when both lines fail.
    # Keep each line visible and eligible for normal reconciliation.
    inspected = {w['sent']['qa_group'] for w in state['watches'].values()
                 if w['lane']=='orders' and (w.get('sent') or {}).get('qa_group')}
    queue = [w for w in state['watches'].values() if w.get('status') == 'Queued'
             and (orders or w['lane'] != 'orders')
             and (seo or w['lane'] != 'seo')
             and (allowed_lanes is None or w['lane'] in allowed_lanes)
             and w['latest'].get('qa_group') not in inspected
             and w.get('eligible') and w['seen'] == now]
    return min(queue, key=lambda w: w['opened'], default=None)
