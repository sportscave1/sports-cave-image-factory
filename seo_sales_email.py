"""Durable post-publication handoff to Email OS. Never submits to a provider."""
import logging
import time
import uuid

import crm_campaign_preparation as preparation
from crm_campaign_progress import read_progress
from crm_campaign_send import review
from crm_campaign_store import CampaignStore
from crm_navigation import require
from crm_resend import Config
import seo_sales_campaign as campaign
import seo_sales_queue as queue
from seo_sales_blog import Review

LOG = logging.getLogger(__name__)


def eligible(job):
    # Pre-rollout emails already in flight keep their existing delivery contract.
    if queue.daily_send(job):
        if not (job.get('shopify_verified_at') and job.get('gid') and job.get('product_handle')
                and job.get('product_destination') is True and not job.get('error')):
            return False
    elif 'distribution' in job:
        pin = job.get('pinterest') or {}
        if (job['distribution'] not in ('standard', 'trial') or pin.get('status') != 'published'
                or pin.get('mode') != job['distribution'] or pin.get('source') != job['id']
                or pin.get('article') != job.get('url', '').rsplit('/', 1)[-1]
                or not str(pin.get('pin_id', '')).isdigit() or not pin.get('sport')):
            return False
    return (job.get('email_on_publish') is True and job.get('publish') is True
            and job.get('step') == 'done' and bool(job.get('url'))
            and not job.get('refresh') and not job.get('repair'))


def stage(mail, phase, label, percent, *, delay=0, finished=False, **details):
    mail.update(phase=phase, label=label, percent=percent, due=time.time()+delay,
                finished=finished, attempts=0, **details)


def start(job):
    if eligible(job) and 'email' not in job:
        identity = str(uuid.uuid5(uuid.NAMESPACE_URL, job['url']+'#journal-email'))
        job['email'] = dict(id=identity)
        stage(job['email'], 'check', 'Checking live post', 10)


def retry(user, key):
    require(user, 'crm_campaigns_manage')
    if not queue.permitted(user) or uuid.UUID(key).hex != key:
        raise PermissionError
    with queue.locked() as (cur, state):
        job = queue._setting(cur, queue.PREFIX+key)
        if not eligible(job) or job['email']['phase'] != 'blocked':
            return
        job.update(owner=user['id'], session=str(user.get('session_version') or 1))
        job['email'].pop('smart_deadline', None)
        job['email'].pop('smart_retry_at', None)
        stage(job['email'], 'check', 'Checking live post', 10, reason='')
        queue.put(cur, state, job)


def check_pin(cur, state, item):
    """Release email work once, under the SEO queue lock, from a matching persisted receipt."""
    job = queue._setting(cur, queue.PREFIX + item['id'])
    article = job['url'].rsplit('/', 1)[-1]
    pin = queue._setting(cur, 'pinterest:pin:' + article)
    progress = job['pinterest']
    status = pin.get('status')
    if (pin.get('source') != job['id'] or pin.get('article') != article
            or pin.get('mode') != job['distribution']):
        progress.update(status='blocked', label='Pinterest receipt mismatch', note='Check publishing history.')
    elif status == 'published':
        progress.update({k: pin.get(k) for k in ('source','article','mode','pin_id','pin_url','sport','published')})
        progress.update(status='published', label='Pinterest published', percent=100, note='')
        if (not progress.get('sport') or not str(progress.get('pin_id') or '').isdigit()
                or progress['pin_url'] != 'https://www.pinterest.com/pin/' + str(progress['pin_id']) + '/'):
            progress.update(status='blocked', label='Incomplete Pin receipt', note='Check publishing history.')
        elif not queue.daily_send(job):
            if eligible(job):
                start(job)
            else:
                progress.update(status='blocked', label='Incomplete Pin receipt', note='Check publishing history.')
    else:
        if status in ('queued', 'checking', 'sending'):
            cur.execute("SELECT value->>'generation' AS generation FROM app_settings WHERE key='pinterest:account'")
            if (cur.fetchone() or {}).get('generation') != pin.get('generation'):
                status = 'blocked'
        label, percent = {
            'queued': ('Pinterest queued', 5), 'checking': ('Checking live Journal', 30),
            'sending': ('Posting to Pinterest', 70), 'review': ('Check Pinterest receipt', 80),
            'failed': ('Pinterest failed', 0), 'blocked': ('Pinterest connection changed', 0)
        }.get(status, ('Check Pinterest', 0))
        progress.update(status=status, label=label, percent=percent, note=pin.get('note', ''),
                        attempts=pin.get('attempts', 0), due=time.time() + (60 if status == 'review' else 10))
    queue.put(cur, state, job)


def monitor(store, mail):
    cid = mail['id']
    apply_progress(mail, read_progress(store, [cid])[cid])


def apply_progress(mail, row):
    # A CRM receipt supersedes any previous review failure or Smart Sending wait.
    for key in ('reason', 'smart_deadline', 'smart_retry_at'):
        mail.pop(key, None)
    counts = {k: row[k] for k in ('total', 'submitted', 'skipped', 'failed', 'held')}
    label = row['title']
    if row['status'] == 'SENDING' and not row['attention']:
        label = (f"Sending · {row['submitted']}/{row['total']} accepted" if row.get('worker_started_at') or row['submitted']
                 else f"Queued · {row['total']} eligible")
    stage(mail, 'sending', label, 60 + int(39*row['percent']), delay=12,
          attention=row['attention'], **counts)
    if row['complete'] or row['status'] in ('FAILED', 'CANCELLED'):
        mail.update(finished=True, phase='result', percent=100, sent=bool(row['complete'] and row['submitted']),
                    attention=row['attention'] or not row['complete'])


def reconcile(store):
    """Follow a later Email OS send even after Companion stopped polling a draft.

    No publication, review or send operation is started here. An existing
    campaign may only move to monitoring or a recorded final result.
    """
    candidates = store.q("""
        WITH visible AS (
            SELECT DISTINCT item->>'id' AS job_id
            FROM app_settings s CROSS JOIN LATERAL jsonb_array_elements(
                coalesce(s.value->'recent','[]') || coalesce(s.value->'email_jobs','[]')
                || coalesce(s.value->'pin_jobs','[]')) item
            WHERE s.key=%s AND (item->>'expires' IS NULL OR (item->>'expires')::float8 > %s)
        )
        SELECT v.job_id, d.id AS campaign_id, j.value->>'updated_at' AS revision
        FROM visible v JOIN app_settings j ON j.key=%s || v.job_id
        JOIN crm_campaign_drafts d ON d.id::text=j.value#>>'{email,id}'
          AND d.document->>'campaign_key' IN ('sc_journal_' || v.job_id, 'sc_journal_product_' || v.job_id)
        WHERE (j.value#>>'{email,phase}' IN ('empty','blocked')
               OR (j.value#>>'{email,phase}'='review' AND j.value#>>'{email,smart_retry_at}' IS NOT NULL)
               OR (j.value#>>'{email,phase}'='result' AND j.value#>>'{email,sent}'='false'))
          AND (EXISTS (SELECT 1 FROM crm_campaign_preparation p WHERE p.campaign_id=d.id)
               OR EXISTS (SELECT 1 FROM crm_campaigns c WHERE c.id=d.id))
        """, (queue.KEY, time.time(), queue.PREFIX))
    if not candidates:
        return
    progress = read_progress(store, [r['campaign_id'] for r in candidates])
    for candidate in candidates:
        cid = str(candidate['campaign_id'])
        row = progress.get(cid)
        if not row:
            continue
        with queue.locked() as (cur, state):
            job = queue._setting(cur, queue.PREFIX + candidate['job_id'])
            mail = job.get('email') or {}
            # Recheck ownership under the same lock as claims and manual retries.
            if (job.get('id') != candidate['job_id'] or job.get('updated_at') != candidate['revision']
                    or job.get('step') != 'done' or queue.draft_only(job)
                    or mail.get('id') != cid or mail.get('lease')):
                continue
            before = dict(mail)
            apply_progress(mail, row)
            if mail['finished'] and {**mail, 'due': before.get('due')} == before:
                continue
            queue.put(cur, state, job)


def wait_for_smart_sending(mail, retry_at):
    # Persist the next review in the existing queue. Never carry forward a
    # recipient list or a snapshot, and don't roll a daily story over indefinitely.
    now = time.time()
    deadline = mail.setdefault('smart_deadline', now + 86400)
    due = max(now + 10, retry_at or now + 300)
    if due > deadline:
        raise Review('Smart Sending still holds this audience. Review the Journal before retrying.')
    stamp = time.strftime('%d %b %H:%M UTC', time.gmtime(due))
    stage(mail, 'review', 'Smart Sending · Auto recheck ' + stamp, 45, smart_retry_at=due)
    mail['due'] = due


def advance(store, shop, job, guard, env=None):
    mail = job['email']
    cid = mail['id']
    if mail['phase'] == 'sending':
        return monitor(store, mail)
    if not eligible(job):
        raise Review('Check the original publication request.')
    user = queue.authorize(job)
    require(user, 'crm_campaigns_manage')
    trial = queue.draft_only(job)
    if not trial and preparation.lookup(store, user, cid):
        stage(mail, 'sending', 'Campaign queued', 60)
        return
    if mail.get('smart_deadline') and time.time() > mail['smart_deadline']:
        raise Review('The automatic email window expired. Review the Journal before retrying.')
    if mail['phase'] == 'check':
        url, hero, name, sid = campaign.delivery_details(shop, store, job)
        if 'distribution' in job and not queue.daily_send(job):
            sport = job['pinterest']['sport']
            if name != ('Combat Sports' if sport == 'Combat' else sport) + ' Buyers':
                raise Review('Pinterest sport and buyer segment differ. Check the featured edition.')
        stage(mail, 'create', 'Creating email', 25, url=url, hero=hero, segment=name, segment_id=sid)
        return
    doc = campaign.document(job, mail['url'], mail['hero'], mail['segment'], mail['segment_id'], shop.namespace)
    title = (('TEST · Journal · ' if trial else 'Journal · ') + job['copy']['headline'])[:150]
    if trial:
        if mail['phase'] != 'create':
            raise Review('Sandbox tests can only create a draft.')
        store.save(user, title, doc, creation_id=cid, env=env)
        stage(mail, 'draft', 'Test draft ready · no email sent', 100, campaign=title, finished=True)
        return
    if mail['phase'] == 'create':
        store.save(user, title, doc, creation_id=cid, env=env)
        stage(mail, 'review', 'Checking email and audience', 45, campaign=title)
        return
    editor = store.draft(cid)
    if (mail['phase'] != 'review' or editor['archived_at'] or editor['version'] != 1
            or editor['document'] != doc or editor['name'] != title):
        raise Review('Campaign changed. Check the draft in Email OS.')
    result = review(shop, store, editor, env)
    counts = result['counts']
    if counts['complete'] and not counts['eligible']:
        if counts.get('excluded', {}).get('smart_sending'):
            wait_for_smart_sending(mail, result.get('smart_retry_at'))
            return
        stage(mail, 'empty', 'Email skipped · no eligible subscribers', 100, finished=True)
        return
    if result['blockers'] or not result['snapshot_id']:
        raise Review('Check Email OS delivery settings, content and audience.')
    if campaign.delivery_details(shop, store, job) != (mail['url'], mail['hero'], mail['segment'], mail['segment_id']):
        raise Review('The publication or buyer segment changed. Check the campaign.')
    user = queue.authorize(job)
    Config(env).require_send()
    if not guard():
        mail['due'] = time.time()+10
        return
    operation = str(uuid.uuid5(uuid.UUID(cid), 'send'))
    preparation.accept(store, user, editor, operation, snapshot_id=result['snapshot_id'],
                       confirmed=True, env=env)
    stage(mail, 'sending', 'Campaign queued', 60, total=counts['eligible'])


def tick(store, shop, env=None):
    if not store.q("""SELECT 1 FROM app_settings WHERE key=%s
                      AND (jsonb_array_length(value->'email_jobs')>0 OR jsonb_array_length(value->'pin_jobs')>0
                           OR jsonb_array_length(value->'draft_jobs')>0)""", (queue.KEY,), True):
        return False
    with queue.locked() as (cur, state):
        if state.get('enabled', True):
            waiting = next((r for r in state.get('pin_jobs', []) if r['due'] <= time.time()), None)
            if waiting:
                # A damaged Pinterest receipt must not starve independent campaign work.
                cur.execute('SAVEPOINT journal_pin_receipt')
                try:
                    check_pin(cur, state, waiting)
                except Exception as exc:
                    cur.execute('ROLLBACK TO SAVEPOINT journal_pin_receipt')
                    LOG.warning('journal_pin_receipt_failed type=%s', type(exc).__name__)
                    state.clear()
                    state.update(queue._setting(cur, queue.KEY))
                    row = next(r for r in state['pin_jobs'] if r['id'] == waiting['id'])
                    row.update(due=time.time()+60, review=True, label='Check Pinterest receipt')
                cur.execute('RELEASE SAVEPOINT journal_pin_receipt')
        work = [*state.get('email_jobs', []), *state.get('draft_jobs', [])]
        item = next((r for r in work if r['due'] <= time.time()
                     and (state.get('enabled', True) or r.get('sending'))), None)
        if not item:
            return False
        key = queue.PREFIX+item['id']
        job = queue._setting(cur, key)
        mail = job['email']
        lease = uuid.uuid4().hex
        mail.update(lease=lease, due=time.time()+600)
        queue.put(cur, state, job)

    def guard():
        with queue.locked() as (cur, state):
            current = queue._setting(cur, key)
            return (state.get('enabled', True) and eligible(current)
                    and current['email'].get('lease') == lease and mail['due'] > time.time())

    try:
        advance(store, shop, job, guard, env)
    except Exception as exc:
        LOG.warning('journal_email_check job=%s stage=%s type=%s', job['id'], mail['phase'], type(exc).__name__)
        mail['attempts'] += 1
        mail['due'] = time.time()+20
        if mail['phase'] == 'sending':
            mail.update(label='Checking delivery status', due=time.time()+30)
            if mail['attempts'] >= 4:
                mail.update(label='Delivery status unavailable · retrying', attention=True)
        elif isinstance(exc, (Review, PermissionError)) or mail['attempts'] >= (12 if isinstance(exc, campaign.Pending) else 4):
            reason = str(exc) if isinstance(exc, Review) else 'Check the live post and Email OS before retrying.'
            stage(mail, 'blocked', 'Email needs attention', mail['percent'], finished=True, reason=reason)
    with queue.locked() as (cur, state):
        current = queue._setting(cur, key)
        if current['email'].get('lease') == lease:
            mail.pop('lease')
            current['email'] = mail
            queue.put(cur, state, current)
    return True


def run(base_store, shop, stop):
    store = CampaignStore(base_store.connect)
    next_check = 0
    while not stop.is_set():
        try:
            worked = tick(store, shop)
        except Exception as exc:
            worked = False
            LOG.warning('journal_email_cycle_failed type=%s', type(exc).__name__)
        if time.monotonic() >= next_check:
            next_check = time.monotonic() + 60
            try:
                reconcile(store)
            except Exception as exc:
                LOG.warning('journal_email_reconcile_failed type=%s', type(exc).__name__)
        stop.wait(1 if worked else 10)
