"""Paired desktop sales posts. Only a click on a saved idea creates work."""
from contextlib import contextmanager
import logging
import re
import time
import uuid

import os_accounts
from seo_companion import connect, _put, _setting, now, permitted
from seo_sales_blog import Review, identity, briefs, parse_copy, reference
from seo_sales_metadata import clean_handle

KEY = 'seo-sales:status'
PREFIX = 'seo-sales:job:'
STEPS = {'prepare': 'Checking edition', 'copy': 'Writing sales copy', 'hero': 'Creating hero',
         'save': 'Saving hidden draft', 'done': 'Draft ready'}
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


def header(state):
    state = state or {}
    pending = state.get('pending', [])
    return dict(enabled=state.get('enabled', True), online=time.time()-state.get('seen', 0)<105,
                jobs=[dict(j, state='waiting' if i else 'running') for i,j in enumerate(pending[:4])],
                waiting=max(0,len(pending)-1))


def label(job):
    if job.get('publish') is True:
        if job['step'] == 'save':
            return 'Publishing to Shopify'
        if job['step'] == 'done':
            return 'Published'
    return STEPS[job['step']]


def put(cur, state, job):
    job['updated_at'] = now()
    _put(cur, PREFIX + job['id'], job)
    items = state['pending']
    for i, row in enumerate(items):
        if row['id'] == job['id']:
            items.pop(i)
            break
    else:
        i = len(items)
    if not job.get('error') and job['step'] != 'done':
        stage = list(STEPS).index(job['step'])
        items.insert(i, dict(id=job['id'], title=job['idea']['title'], label=label(job),
                             stage=stage, percent=stage*25+5, updated_at=job['updated_at']))


def transition(job, step):
    job.update(step=step, marker='SC_SEO_' + uuid.uuid4().hex + '_' + step, sent=False,
               started=0, error='', lease='', until=0)


def change(user, *, idea=None, retry=None, enabled=None, collect_marker=None):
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
            job = dict(id=key, idea=idea, publish=True)
            transition(job, 'prepare')
        job.update(owner=user['id'], session=str(user.get('session_version') or 1))
        put(cur, state, job)


def dashboard(user):
    if not permitted(user):
        raise PermissionError
    with connect() as conn, conn.cursor() as cur:
        state = _setting(cur, KEY)
        cur.execute("""SELECT value - 'prompt' - 'photos' - 'ref' AS job FROM app_settings
                       WHERE key LIKE %s ORDER BY (value->>'step'='done'), updated_at DESC LIMIT 40""",
                    (PREFIX+'%',))
        return state, [r['job'] for r in cur.fetchall()]


def authorize(job):
    user = os_accounts.DEFAULT_STORE.get_user(job['owner'])
    if not permitted(user) or str(user.get('session_version') or 1) != job['session']:
        raise Review('The requester session has changed. Sign in and retry.')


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
        p, ref = shop.select(job['idea'])
        prompt, photos = briefs(job['idea'], p, job['id'])
        job.update(gid=p['id'], product_handle=p['handle'], product=p['title'], ref=ref,
                   prompt=prompt, photos=photos)
        transition(job, 'copy')
    elif action == 'copy':
        c = parse_copy(data.decode('utf8', errors='replace'))
        job.update(copy=c, handle=clean_handle(c['slug']), prompt=job['photos'][c['room']-1])
        transition(job, 'hero')
    elif action == 'hero':
        job['file'] = shop.upload(job, data)
        transition(job, 'save')
    elif job['step'] == 'save':
        def reserve():
            authorize(job)
            with locked() as (cur, state):
                current = _setting(cur, PREFIX+job['id'])
                if current.get('reserved') or current.get('lease') != job['lease']:
                    raise Review('Checking an earlier Shopify request.')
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
            if step in ('copy','hero'):
                try:
                    authorize(job)
                except Review as exc:
                    job['error'] = str(exc)
                    put(cur, state, job)
                    return {}
                if action == 'poll':
                    return dict(id=job['id'], step=step, marker=job['marker'], sent=job['sent'],
                                prompt=job['marker']+' '+job['prompt'])
                if action == 'permit' and not job['sent']:
                    job['sent'] = True
                    put(cur, state, job)
                    return {'ok': True}
                if not ((action == step and job['sent']) or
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
    limit = {'hero': 15*1024**2, 'copy': 12000}.get(event.get('action'), 0)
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
