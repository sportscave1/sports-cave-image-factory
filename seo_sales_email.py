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
        stage(job['email'], 'check', 'Checking live post', 10, reason='')
        queue.put(cur, state, job)


def monitor(store, mail):
    cid = mail['id']
    row = read_progress(store, [cid])[cid]
    counts = {k: row[k] for k in ('total', 'submitted', 'skipped', 'failed', 'held')}
    stage(mail, 'sending', row['title'], 60 + int(39*row['percent']), delay=12,
          attention=row['attention'], **counts)
    if row['complete'] or row['status'] in ('FAILED', 'CANCELLED'):
        mail.update(finished=True, phase='result', percent=100)


def advance(store, shop, job, guard, env=None):
    mail = job['email']
    cid = mail['id']
    if mail['phase'] == 'sending':
        return monitor(store, mail)
    if not eligible(job):
        raise Review('Check the original publication request.')
    user = queue.authorize(job)
    require(user, 'crm_campaigns_manage')
    if preparation.lookup(store, user, cid):
        stage(mail, 'sending', 'Campaign queued', 60)
        return
    if mail['phase'] == 'check':
        url, hero = campaign.live_post(job)
        name, sid = campaign.segment(shop, store, job)
        stage(mail, 'create', 'Creating email', 25, url=url, hero=hero, segment=name, segment_id=sid)
        return
    doc = campaign.document(job, mail['url'], mail['hero'], mail['segment'], mail['segment_id'], shop.namespace)
    title = ('Journal · '+job['copy']['headline'])[:150]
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
        stage(mail, 'empty', 'Email skipped · no eligible subscribers', 100, finished=True)
        return
    if result['blockers'] or not result['snapshot_id']:
        raise Review('Check Email OS delivery settings, content and audience.')
    if (campaign.live_post(job) != (mail['url'], mail['hero'])
            or campaign.segment(shop, store, job) != (mail['segment'], mail['segment_id'])):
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
                      AND jsonb_array_length(value->'email_jobs')>0""", (queue.KEY,), True):
        return False
    with queue.locked() as (cur, state):
        item = next((r for r in state.get('email_jobs', []) if r['due'] <= time.time()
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
    while not stop.is_set():
        try:
            worked = tick(store, shop)
        except Exception as exc:
            worked = False
            LOG.warning('journal_email_cycle_failed type=%s', type(exc).__name__)
        stop.wait(1 if worked else 10)
