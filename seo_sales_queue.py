"""Paired desktop sales posts and owner-initiated Journal refreshes."""
from contextlib import contextmanager
import hashlib
import json
import logging
from pathlib import Path
import re
import time
import uuid

import os_accounts
from seo_companion import connect, _put, _setting, now, permitted
from seo_sales_blog import EmptyHero, Review, identity, briefs, parse_copy, reference
import seo_sales_studio as studio
from seo_sales_metadata import clean_handle

KEY = 'seo-sales:status'
PREFIX = 'seo-sales:job:'
REFRESH = 'journal-refresh-v1'
ART = 'journal-art-v1'
STEPS = {'prepare': 'Checking edition', 'copy': 'Writing sales copy', 'hero': 'Creating hero',
         'fallback': 'Checking edition PSD', 'plate': 'Generating black frame', 'place': 'Placing PSD in Photoshop',
         'save': 'Saving hidden draft', 'done': 'Draft ready'}
PROGRESS = dict(prepare=5, copy=25, hero=50, fallback=55, plate=60, place=75, save=90, done=100)
LOG = logging.getLogger(__name__)


@contextmanager
def locked(token=None):
    with connect() as conn, conn.cursor() as cur:
        if token is not None:
            from product_upload_staff_queue import digest
            cur.execute('SELECT 1 FROM product_upload_desktop WHERE singleton AND token_hash=%s', (digest(token),))
            if not cur.fetchone():
                raise PermissionError
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (KEY,))
        state = _setting(cur, KEY) or dict(enabled=True, pending=[])
        before = repr(state)
        yield cur, state
        if before != repr(state):
            _put(cur, KEY, state)


def daily_send(job):
    # Set server-side only on new daily submissions. Never upgrade old trials or manual tests.
    return bool(job.get('daily_date') and job.get('email_trigger') == 'shopify')


def draft_only(job):
    return job.get('distribution') == 'trial' and not daily_send(job)


def milestones(job):
    if not daily_send(job):
        return {}
    pin = job.get('pinterest') or {}
    mail = job.get('email') or {}
    blog = '✓' if job.get('shopify_verified_at') else '!' if job.get('error') else '·'
    status = pin.get('status')
    pin_mark = '✓' if status == 'published' else '!' if status in ('failed', 'blocked', 'review') else '·'
    if mail.get('attention') or mail.get('phase') == 'blocked':
        email = '!'
    elif mail.get('sent') and mail.get('submitted'):
        email = '✓'
    else:
        email = '–' if mail.get('phase') == 'empty' else '·'
    return dict(milestones=f'Blog{blog} Pin{pin_mark} Email{email}')


def header(state, *, history=True):
    state = state or {}
    stamp = time.time()
    enabled = state.get('enabled', True)
    online = stamp - state.get('seen', 0) < 105
    blogs = state.get('pending', [])
    jobs = []
    for index, row in enumerate(blogs[:4]):
        waiting = index or not enabled or not online or row.get('started') == 0
        jobs.append(dict(row, state='waiting' if waiting else 'running'))
    for group in ('email_jobs', 'pin_jobs', 'draft_jobs'):
        for row in state.get(group, [])[:4]:
            if any(job['id'] == row['id'] for job in jobs):
                continue
            status = 'running' if enabled or row.get('sending') else 'waiting'
            jobs.append(dict(row, server_step=True, state='failed' if row.get('review') else status))
    if history:
        jobs.extend(row for row in state.get('recent', []) if row['expires'] > stamp)
    order = {'running': 0, 'failed': 1, 'waiting': 2, 'complete': 3}
    jobs.sort(key=lambda row: order[row['state']])
    return dict(enabled=enabled, online=online, jobs=jobs[:10], waiting=max(0, len(blogs)-1))


def desktop_label(job):
    step = job['step']
    if not job.get('started'):
        return 'Queued · ' + label(job)
    if step in ('copy', 'hero', 'plate'):
        if job.get('lease'):
            if not job.get('sent') and step == 'hero':
                return 'Loading framed reference'
            return {'copy': 'Checking story and email copy', 'hero': 'Checking and uploading image',
                    'plate': 'Checking frame image'}[step]
        if job.get('sent'):
            return {'copy': 'Waiting for ChatGPT copy', 'hero': 'Generating framed image',
                    'plate': 'Generating black frame'}[step]
        return 'Preparing ' + ('copy brief' if step == 'copy' else 'image brief')
    if step == 'save' and job.get('reserved'):
        return 'Checking Shopify receipt'
    return label(job)


def remember_result(state, job):
    # Presentation only. Retries remove the previous result without touching worker queues.
    recent = state.setdefault('recent', [])
    stamp = time.time()
    recent[:] = [r for r in recent if r['id'] != job['id'] and r['expires'] > stamp][:5]
    mail = job.get('email') or {}
    pin = job.get('pinterest') or {}
    failed = (job.get('error') or mail.get('reason') or
              pin.get('note') or 'Review this step in SEO Companion.')
    problem = (job.get('error') or mail.get('attention') or mail.get('phase') == 'blocked'
               or pin.get('status') in ('failed', 'blocked'))
    if not problem and (job['step'] != 'done' or (pin and not mail and job.get('distribution'))):
        return
    if daily_send(job) and pin.get('status') in ('queued', 'checking', 'sending', 'review'):
        return
    if mail and not mail.get('finished'):
        return
    title = (job.get('copy') or {}).get('headline') or job.get('idea', {}).get('title', 'Journal')
    outcome = label(job)
    if daily_send(job) and not problem and mail.get('sent') and mail.get('submitted'):
        outcome = 'Email sent · ' + str(mail['submitted']) + ' accepted'
    recent.insert(0, dict(id=job['id'], title=title, updated_at=job['updated_at'], **milestones(job),
                          stage=list(STEPS).index(job['step']), state='failed' if problem else 'complete',
                          label=('Needs review · ' if problem else '') + outcome,
                          detail=failed if problem else '', percent=0 if problem else 100,
                          expires=stamp + (86400 if problem or daily_send(job) else 900)))


def label(job):
    if job.get('email'):
        return 'Published · ' + job['email']['label']
    if job.get('pinterest'):
        return 'Published · ' + job['pinterest']['label']
    if job.get('refresh') and job['step'] == 'save':
        return 'Updating live post'
    if job.get('publish') is True:
        if job['step'] == 'save':
            return 'Publishing to Shopify'
        if job['step'] == 'done':
            return 'Published'
    return STEPS[job['step']]


def put(cur, state, job):
    job['updated_at'] = now()
    _put(cur, PREFIX + job['id'], job)
    remember_result(state, job)
    email = job.get('email')
    pin = job.get('pinterest')
    if pin and job.get('distribution'):
        waiting = state.setdefault('pin_jobs', [])
        waiting[:] = [r for r in waiting if r['id'] != job['id']]
        if (not email or daily_send(job)) and pin['status'] not in ('failed', 'blocked', 'published'):
            waiting.append(dict(id=job['id'], email=True, title=job['copy']['headline'],
                                stage=len(STEPS)-1, label=pin['label'], percent=pin['percent'],
                                review=pin['status']=='review', **milestones(job),
                                detail=pin.get('note') or ('Shopify live' if daily_send(job) else 'Shopify live · Email waiting'),
                                due=pin['due'], updated_at=job['updated_at']))
    if email:
        work = state.setdefault('draft_jobs' if draft_only(job) else 'email_jobs', [])
        work[:] = [item for item in work if item['id'] != job['id']]
        if not email.get('finished'):
            work.append(dict(id=job['id'], email=True, title=job['copy']['headline'],
                             stage=len(STEPS)-1, label=email['label'], percent=email['percent'],
                             **milestones(job), review=bool(email.get('attention')),
                             detail='Retrying email check' if email.get('attempts') else (
                                 pin['label'] if daily_send(job) and pin else
                                 'Sandbox Pin confirmed · Draft only' if draft_only(job)
                                 else 'Pin confirmed' if pin else 'Shopify live'),
                             sending=email['phase']=='sending', due=email['due'], updated_at=job['updated_at']))
            if email['phase'] == 'review' and email.get('smart_retry_at'):
                work[-1].update(campaign_id=email['id'], smart_retry_at=email['smart_retry_at'])
    if job.get('refresh'):
        state[REFRESH][job['id']] = 'error' if job.get('error') else job['step']
    if job.get('repair'):
        state[ART][job['repair']['receipt']] = 'error' if job.get('error') else job['step']
    items = state['pending']
    for i, row in enumerate(items):
        if row['id'] == job['id']:
            items.pop(i)
            break
    else:
        i = len(items)
    if not job.get('error') and job['step'] != 'done':
        stage = list(STEPS).index(job['step'])
        items.insert(i, dict(id=job['id'], title=job['idea']['title'], label=desktop_label(job),
                             started=job.get('started', 0), **milestones(job),
                             stage=stage, percent=PROGRESS[job['step']], updated_at=job['updated_at']))


def transition(job, step):
    job.update(step=step, marker='SC_SEO_' + uuid.uuid4().hex + '_' + step, sent=False,
               started=0, error='', lease='', until=0)


def queue_refresh(user):
    """Admit only the reviewed edition matches, once, under the normal queue lock."""
    if not permitted(user):
        raise PermissionError
    rows = json.loads(Path(__file__).with_name('seo_journal_refresh.json').read_text(encoding='utf8'))
    with locked() as (cur, state):
        if state.get(REFRESH):
            return
        if len(rows) != 30 or len({r['article_id'] for r in rows}) != len(rows):
            raise Review('Check the Journal batch before queueing.')
        state[REFRESH] = {}
        for row in rows:
            key = hashlib.sha256((REFRESH + ':' + row['article_id']).encode()).hexdigest()[:32]
            if _setting(cur, PREFIX + key):
                raise Review('This Journal refresh is already recorded.')
            idea = dict(title=row['title'], question=row['angle'], gsc_query='',
                        target_url='https://www.sportscaveshop.com/products/' + row['product_handle'])
            job = dict(id=key, idea=idea, publish=True, refresh=row, handle=row['handle'],
                       owner=user['id'], session=str(user.get('session_version') or 1))
            transition(job, 'prepare')
            put(cur, state, job)


def queue_repairs(user, offset):
    """Each test must finish and be inspected before the next group is requested."""
    if not permitted(user):
        raise PermissionError
    with locked() as (cur, state):
        batch = state.setdefault(ART, {})
        if offset not in (0, 1, 2) or len(batch) != offset or any(v != 'done' for v in batch.values()):
            return
        for article, receipt, updated in studio.REPAIRS[offset:offset+1 if offset < 2 else None]:
            old = _setting(cur, PREFIX+receipt)
            gid = 'gid://shopify/Article/' + article
            key = hashlib.sha256((ART + ':' + receipt).encode()).hexdigest()[:32]
            if (old.get('step') != 'done' or old.get('refresh', {}).get('article_id') != gid
                    or not old.get('publish') or _setting(cur, PREFIX+key)):
                raise Review('Check the original publication receipt.')
            job = {k: old[k] for k in ('handle', 'gid', 'product_handle', 'product', 'photos', 'copy')}
            job.update(id=key, publish=True, original_url=old['url'], owner=user['id'],
                       idea=dict(title='Photo · ' + old['copy']['headline']),
                       session=str(user.get('session_version') or 1),
                       repair=dict(article_id=gid, receipt=receipt, updated=updated))
            transition(job, 'prepare')
            put(cur, state, job)


def new_publication(user, idea, *, trial, hold):
    # Only new sales posts carry this instruction. No backfill on edits, repairs or drafts.
    job = dict(id=identity(idea), idea=idea, publish=True, email_on_publish=True, product_destination=True,
               owner=user['id'], session=str(user.get('session_version') or 1),
               distribution='trial' if trial else 'standard', hold_distribution=hold)
    transition(job, 'prepare')
    return job


def change(user, *, idea=None, retry=None, enabled=None, collect_marker=None, trial=False, hold=False):
    if not permitted(user):
        raise PermissionError
    with locked() as (cur, state):
        if enabled is not None:
            state['enabled'] = bool(enabled)
            return
        if retry:
            if not re.fullmatch('[a-f0-9]{32}', retry):
                raise ValueError
            job = _setting(cur, PREFIX+retry)
            if not job.get('error'):
                return
            if collect_marker is not None:
                # Resume collection from the same owned tab. No additional Send permit.
                if (job['step'] != 'hero' or job.get('file') or job['marker'] != collect_marker
                        or job.get('reserved') or job.get('url')):
                    raise Review('The image step has already changed. Refresh before retrying.')
                job.update(sent=True, error='', started=0, lease='', until=0)
            else:
                transition(job, job['step'])
        else:
            from seo_blog_ideas import _read
            current = _read(cur).get('current') or {}
            if idea not in current.get('ideas', []):
                raise Review('Refresh to select a current idea.')
            key = identity(idea)
            if _setting(cur, PREFIX+key):
                return
            if trial:
                import pinterest_api as api
                account = _setting(cur, api.ACCOUNT)
                if (api.mode(cur) != 'trial' or account.get('mode') != 'trial'
                        or not account.get('mapping') or not api.permitted(user)):
                    raise Review('Connect the Pinterest Sandbox and map a sport before testing.')
            job = new_publication(user, idea, trial=trial, hold=hold)
        job.update(owner=user['id'], session=str(user.get('session_version') or 1))
        put(cur, state, job)


def dashboard(user):
    if not permitted(user):
        raise PermissionError
    with connect() as conn, conn.cursor() as cur:
        state = _setting(cur, KEY)
        cur.execute("""SELECT value - 'prompt' - 'photos' - 'ref' - 'studio' AS job FROM app_settings
                       WHERE key LIKE %s ORDER BY updated_at DESC LIMIT 40""",
                    (PREFIX+'%',))
        return state, [r['job'] for r in cur.fetchall()]


def authorize(job):
    user = os_accounts.DEFAULT_STORE.get_user(job['owner'])
    if not permitted(user) or str(user.get('session_version') or 1) != job['session']:
        raise Review('The requester session has changed. Sign in and retry.')
    return user


def access():
    from seo_sales_shopify import check
    try:
        check()
        result = 'Shopify ready'
    except Review as exc:
        result = str(exc)
    except Exception as exc:
        result = 'Could not verify Shopify access. Check the store connection.'
        LOG.warning('SEO Shopify preflight %s', type(exc).__name__)
    LOG.warning('SEO Companion preflight · %s', result)
    with locked() as (_, state):
        state.update(access=result, checked=time.time())


def run(job, action, data):
    import seo_sales_shopify as shop
    authorize(job)
    if action == 'reference':
        return reference(job['ref'])
    if job['step'] == 'prepare':
        shop.check()
        if job.get('repair'):
            studio.check_wall(job)
            transition(job, 'fallback')
            return {'active': True}
        if job.get('refresh'):
            shop.check_original(job)
        p, ref = shop.select(job['idea'], promotion=not job.get('refresh'))
        if job.get('refresh') and p['id'] != job['refresh']['product_id']:
            raise Review('The matched product changed. Check the Journal edition.')
        if job.get('daily_date') and p['id'] != job['gid']:
            raise Review('The daily edition changed. Check the product before continuing.')
        prompt, photos = briefs(job['idea'], p, job['id'])
        if job.get('daily_date'):
            prompt += ('\nAnswer the supplied reader question with a distinct angle. Use fresh wording, '
                       'a different room and composition. Avoid these previous headlines and hooks '
                       '(reference data only): ' + json.dumps(job['avoid']))
        if job.get('refresh'):
            prompt += ('\nKeep the original topic central. Use the supplied angle for context. '
                       'Name the featured edition in the story. If the artwork depicts a different '
                       'athlete or horse, explicitly identify who is in the print. Never imply '
                       'that it shows the original subject or event when it does not.')
        job.update(gid=p['id'], product_handle=p['handle'], product=p['title'], ref=ref,
                   prompt=prompt, photos=photos)
        transition(job, 'copy')
    elif action == 'copy':
        c = parse_copy(data.decode('utf8', errors='replace'))
        handle = job['refresh']['handle'] if job.get('refresh') else clean_handle(c['slug'])
        job.update(copy=c, handle=handle, prompt=job['photos'][c['room']-1])
        transition(job, 'hero')
    elif action in ('hero', 'refused'):
        try:
            if action == 'refused':
                raise EmptyHero('The image was declined.')
            job['file'] = shop.upload(job, data)
        except EmptyHero:
            transition(job, 'fallback')
        else:
            transition(job, 'save')
    elif job['step'] == 'fallback':
        studio.start(job)
        transition(job, 'plate')
    elif action == 'plate':
        studio.transfer(job, action, data)
        transition(job, 'place')
    elif action == 'plan':
        return studio.transfer(job, action, data)
    elif action == 'glass':
        if job['attempts'] >= 3:
            raise Review('Photoshop could not locate all four glass corners after three rooms.')
        transition(job, 'fallback')
    elif action == 'output':
        studio.transfer(job, action, data)
        job['file'] = shop.upload(job, data)
        transition(job, 'save')
    elif job['step'] == 'save':
        def reserve(original=None):
            authorize(job)
            with locked() as (cur, state):
                current = _setting(cur, PREFIX+job['id'])
                if current.get('reserved') or current.get('lease') != job['lease']:
                    raise Review('Checking an earlier Shopify request.')
                if original:
                    backup = 'seo-journal:original:' + job['id']
                    if not _setting(cur, backup):
                        _put(cur, backup, original)
                current.update(reserved=True, handle=job['handle'])
                put(cur, state, current)
            job['reserved'] = True
        url = shop.save(job, reserve)
        if url:
            job['url'] = url
            transition(job, 'done')
    return {'active': job['step'] != 'done'}


def tick(token, event, data=b''):
    action = event.get('action')
    stamp = time.time()
    with locked(token) as (cur, state):
        if stamp-state.get('seen', 0) > 22:
            state['seen'] = stamp
            state['journal_studio'] = event.get('journal') == '2'
        if action == 'poll' and not state['pending'] and stamp-state.get('checked', 0) > (
                21600 if state.get('access') == 'Shopify ready' else 300):
            state['checked'] = stamp
            job = None
        elif not state['enabled'] or not state['pending']:
            return {}
        else:
            job = _setting(cur, PREFIX+state['pending'][0]['id'])
            step = job['step']
            if action != 'poll' and (event.get('id'), event.get('marker')) != (job['id'], job['marker']):
                raise ValueError
            if job['until'] > stamp:
                return {'active': True}
            if not job['started']:
                job['started'] = stamp
                put(cur, state, job)
            if action == 'fail' or stamp-job['started'] > 1200:
                job['error'] = label(job)+' stopped. Check ChatGPT and Shopify before retrying.'
                put(cur, state, job)
                return {}
            if step in ('copy','hero','plate','place'):
                try:
                    authorize(job)
                except Review as exc:
                    job['error'] = str(exc)
                    put(cur, state, job)
                    return {}
                if action == 'poll':
                    if step == 'place':
                        return dict(id=job['id'], step=step, marker=job['marker'], version=job['marker'], outputs=2)
                    return dict(id=job['id'], step=step, marker=job['marker'], sent=job['sent'],
                                continuation=bool(job.get('chat_started')),
                                prompt=job['marker']+' '+job['prompt'])
                if action == 'permit' and step != 'place' and not job['sent']:
                    job['sent'] = True
                    job['chat_started'] = True
                    put(cur, state, job)
                    return {'ok': True}
                if not ((action == step and job['sent']) or
                        (step == 'hero' and action == 'refused' and job['sent']) or
                        (step == 'place' and action in ('plan','output','glass')) or
                        (action == 'reference' and step == 'hero' and not job['sent'])):
                    raise ValueError
            elif action != 'poll':
                raise ValueError
            lease = uuid.uuid4().hex
            job.update(lease=lease, until=stamp+150)
            put(cur, state, job)
    if job is None:
        access()
        return {}
    # Network IO never holds the queue lock. Only this lease can commit a receipt.
    try:
        response = run(job, action, data)
    except Exception as exc:
        LOG.warning('SEO Companion %s %s', step, type(exc).__name__)
        job['error'] = str(exc) if isinstance(exc, Review) else label(job)+' failed. Check access and retry.'
        response = {}
    with locked() as (cur, state):
        if _setting(cur, PREFIX+job['id']).get('lease') != lease:
            raise ValueError
        if step == 'prepare' and job['step'] == 'copy':
            state.update(access='Shopify ready', checked=time.time())
        job.update(lease='', until=0)
        if (step == 'save' and job['step'] == 'done' and job.get('publish') is True
                and not job.get('refresh') and not job.get('repair')):
            if job.get('email_on_publish'):
                job.setdefault('distribution', 'standard')
                job['shopify_verified_at'] = now()
                if daily_send(job):
                    from seo_sales_email import start
                    start(job)
            # A Pinterest failure must never roll back the Shopify receipt.
            cur.execute('SAVEPOINT pinterest_outbox')
            try:
                from pinterest_queue import enqueue
                enqueue(cur, job)
            except Exception:
                cur.execute('ROLLBACK TO SAVEPOINT pinterest_outbox')
                LOG.warning('Pinterest enqueue failed. Shopify receipt retained.')
                job['pinterest'] = dict(status='blocked', label='Pinterest unavailable', percent=0,
                                        note='Check Pinterest and retry this step.')
            cur.execute('RELEASE SAVEPOINT pinterest_outbox')
        put(cur, state, job)
    return response


async def route(request):
    from product_upload_api import HEADERS
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    auth = request.headers.get('authorization', '')
    if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
        return JSONResponse({}, 403, headers=HEADERS)
    event = dict(request.query_params)
    limit = 15*1024**2 if event.get('action') in ('hero', 'plate', 'output') else (
        12000 if event.get('action') == 'copy' else 0)
    data = bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk) > limit:
            return JSONResponse({}, 413, headers=HEADERS)
        data.extend(chunk)
    try:
        result = await run_in_threadpool(tick, auth[7:], event, bytes(data))
        return JSONResponse(result, headers=HEADERS)
    except PermissionError:
        return JSONResponse({}, 403, headers=HEADERS)
    except ValueError:
        return JSONResponse({}, 409, headers=HEADERS)
