"""Pinterest v5. OAuth and all credentials stay in the primary OS process."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from contextlib import contextmanager
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, RedirectResponse

import os_accounts
import sc_auth
from google_seo_api import _request_admin
from seo_companion import _put, _setting, connect

ROOT = '/api/os/pinterest/oauth/'
ORIGIN = 'https://sports-cave-image-factory.onrender.com'
REDIRECT = ORIGIN + ROOT + 'callback'
SCOPES = ('boards:read', 'pins:read', 'pins:write')
ACCOUNT = 'pinterest:account'
STATE = 'pinterest:oauth'
TRIAL = 'pinterest:trial'
API = {'trial': 'https://api-sandbox.pinterest.com/v5', 'standard': 'https://api.pinterest.com/v5'}


class Problem(Exception):
    """Only operator-safe literal messages may cross the API boundary."""

    def __init__(self, message, *, retry=0, uncertain=False, status=0):
        super().__init__(message)
        self.retry, self.uncertain, self.status = retry, uncertain, status


def permitted(user):
    return os_accounts.is_reporting_owner(user) and os_accounts.can_access_page(user, 'Social Media')


def cipher():
    # Isolate providers with a dedicated derived key from the OS OAuth root.
    key = os.environ['GOOGLE_TOKEN_ENCRYPTION_KEY'].strip().encode('ascii')
    Fernet(key)
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=b'sports-cave/pinterest/v1').derive(base64.urlsafe_b64decode(key))
    return Fernet(base64.urlsafe_b64encode(derived))


def configured():
    try:
        cipher()
        return (all(os.getenv(k, '').strip() for k in ('PINTEREST_APP_ID', 'PINTEREST_APP_SECRET'))
                and os.getenv('PINTEREST_REDIRECT_URI') == REDIRECT)
    except (KeyError, ValueError, TypeError):
        return False


@contextmanager
def locked():
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (ACCOUNT,))
        yield cur, _setting(cur, ACCOUNT)


def mode(cur):
    confirmed = os.getenv('PINTEREST_CONFIRMED_TRIAL_PIN', '')
    if (os.getenv('PINTEREST_STANDARD_APPROVED') == 'true' and confirmed.isdigit()
            and _setting(cur, TRIAL).get('pin_id') == confirmed):
        return 'standard'
    return 'trial'


def check(cur, account, generation):
    if not generation or account.get('generation') != generation or account['mode'] != mode(cur):
        raise Problem('Connection changed. Refresh and reconnect Pinterest.')


def call(env, method, path, **kwargs):
    create = method == 'POST' and path != '/oauth/token'
    try:
        response = requests.request(method, API[env] + path, timeout=(4, 15),
                                    allow_redirects=False, **kwargs)
    except requests.ConnectTimeout:
        raise Problem('Pinterest connection timed out.', retry=60) from None
    except requests.RequestException:
        raise Problem('Pinterest did not confirm the response.', retry=0 if create else 60,
                      uncertain=create) from None
    status = response.status_code
    if status == 429:
        delay = response.headers.get('Retry-After', '')
        raise Problem('Pinterest rate limit reached.', retry=int(delay) if delay.isdigit() and int(delay) else 300)
    if status >= 500 or status == 408:
        raise Problem('Pinterest service unavailable.', retry=0 if create else 60, uncertain=create)
    if not 200 <= status < 300:
        raise Problem(f'Pinterest returned HTTP {status}. Check permissions, board and media.', status=status)
    try:
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError
        return result
    except ValueError:
        raise Problem('Pinterest returned an incomplete response.', uncertain=create) from None


def exchange(env, data, previous=None):
    result = call(env, 'POST', '/oauth/token', data=data,
                  auth=(os.environ['PINTEREST_APP_ID'].strip(), os.environ['PINTEREST_APP_SECRET'].strip()))
    scopes = set(re.split(r'[,\s]+', result.get('scope', '')))
    refresh = result.get('refresh_token') or previous
    if not refresh or not result.get('access_token') or not set(SCOPES) <= scopes:
        raise Problem('Reconnect with all requested permissions.')
    raw = json.dumps([result['access_token'], refresh]).encode()
    return dict(vault=cipher().encrypt(raw).decode(), expires=time.time() + int(result['expires_in']),
                board_write='boards:write' in scopes, refresh_until=0, attention=False)


def access(generation, *, rejected=None):
    with locked() as (cur, account):
        check(cur, account, generation)
        token, refresh = json.loads(cipher().decrypt(account['vault'].encode()))
        if account['expires'] > time.time() + 600 and rejected != token:
            return account['mode'], token
        if account.get('attention'):
            raise Problem('Reconnect Pinterest to renew access.')
        if account.get('refresh_until', 0) > time.time():
            raise Problem('Pinterest renewal in progress.', retry=60)
        account['refresh_until'] = time.time() + 90
        _put(cur, ACCOUNT, account)
    try:
        updated = exchange(account['mode'], dict(grant_type='refresh_token', refresh_token=refresh), refresh)
    except Problem as exc:
        with locked() as (cur, current):
            check(cur, current, generation)
            current.update(attention=not exc.retry, refresh_until=time.time() + (exc.retry or 0))
            _put(cur, ACCOUNT, current)
        raise
    with locked() as (cur, current):
        check(cur, current, generation)
        current.update(updated)
        _put(cur, ACCOUNT, current)
    return current['mode'], json.loads(cipher().decrypt(updated['vault'].encode()))[0]


def request(generation, method, path, **kwargs):
    env, token = access(generation)
    try:
        return call(env, method, path, headers={'Authorization': 'Bearer ' + token}, **kwargs)
    except Problem as exc:
        if exc.status != 401:
            raise
    env, token = access(generation, rejected=token)
    return call(env, method, path, headers={'Authorization': 'Bearer ' + token}, **kwargs)


def boards(generation):
    options, params = {}, {'page_size': 250}
    for _ in range(30):
        page = request(generation, 'GET', '/boards', params=params)
        for item in page['items']:
            if str(item['id']).isdigit():
                options[item['id']] = item['name']
        if not page.get('bookmark'):
            return options
        params = dict(params, bookmark=page['bookmark'])
    raise Problem('Too many board pages to load safely.')


def create_test_board(generation):
    with locked() as (cur, account):
        check(cur, account, generation)
        if account['mode'] != 'trial' or not account['board_write']:
            raise PermissionError
    if boards(generation):
        raise Problem('A Sandbox board already exists. Refresh boards.')
    request(generation, 'POST', '/boards', json={'name': 'Sports Cave Journal • Trial'})


def retire(cur):
    # Never replay pending work against a different Pinterest account.
    trial = _setting(cur, TRIAL)
    if trial.get('status') in ('queued', 'checking'):
        _put(cur, TRIAL, dict(trial, status='failed', note='Connection changed. Preview again.'))
    elif trial.get('status') == 'sending':
        _put(cur, TRIAL, dict(trial, status='review', note='Check Pinterest before any further action.'))


def disconnect(generation):
    with locked() as (cur, account):
        if account.get('generation') != generation:
            raise PermissionError
        retire(cur)
        _put(cur, ACCOUNT, {})
        _put(cur, STATE, {})


def handshake(request):
    user = _request_admin(request)
    if not permitted(user) or not configured():
        raise PermissionError
    binding = hashlib.sha256(request.cookies[sc_auth.AUTH_COOKIE_NAME].encode()).hexdigest()
    if request.url.path == ROOT + 'connect':
        state = secrets.token_urlsafe(32)
        with locked() as (cur, account):
            env = mode(cur)
            extra = request.query_params.get('create') == '1'
            if extra and (env != 'trial' or account.get('mode') != 'trial' or account.get('mapping')):
                raise PermissionError
            _put(cur, STATE, dict(digest=hashlib.sha256(state.encode()).hexdigest(), binding=binding,
                                  until=time.time()+600, env=env, nonce=secrets.token_hex(16)))
        scopes = SCOPES + (('boards:write',) if extra else ())
        return 'https://www.pinterest.com/oauth/?' + urlencode(dict(
            client_id=os.environ['PINTEREST_APP_ID'].strip(), redirect_uri=REDIRECT,
            response_type='code', scope=','.join(scopes), state=state))
    with locked() as (cur, _):
        entry = _setting(cur, STATE)
        digest = hashlib.sha256(request.query_params.get('state', '').encode()).hexdigest()
        if ('digest' not in entry or entry['until'] < time.time() or entry['binding'] != binding
                or entry['env'] != mode(cur) or not hmac.compare_digest(entry['digest'], digest)):
            raise PermissionError
        _put(cur, STATE, {'pending': entry['nonce']})
    code = request.query_params.get('code')
    if not code or request.query_params.get('error'):
        raise PermissionError
    account = exchange(entry['env'], dict(grant_type='authorization_code', code=code,
                                          redirect_uri=REDIRECT, continuous_refresh='true'))
    account.update(mode=entry['env'], generation=secrets.token_hex(16), mapping={}, enabled=False)
    with locked() as (cur, _):
        if _setting(cur, STATE).get('pending') != entry['nonce'] or mode(cur) != entry['env']:
            raise PermissionError
        retire(cur)
        _put(cur, ACCOUNT, account)
        _put(cur, STATE, {})
    return 'connected'


async def oauth(request):
    try:
        target = await run_in_threadpool(handshake, request)
    except Exception:
        target = 'attention'
    headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
               'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"}
    if request.url.path == ROOT + 'connect' and target.startswith('https://www.pinterest.com/oauth/?'):
        return RedirectResponse(target, status_code=303, headers=headers)
    # Pinterest requires the registered URI to be terminal, including direct visits.
    success = target == 'connected'
    message = ('Pinterest connected. Test board access in Social Media.' if success else
               'Open Social Media in Sports Cave OS and connect Pinterest as the signed-in reporting owner.')
    result = 'connected' if success else 'attention'
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Pinterest | Sports Cave OS</title><main><h1>Sports Cave OS</h1>'
        f'<p>{message}</p><a href="/?page=social_media&amp;pinterest={result}">'
        'Return to Social Media</a></main></html>', headers=headers)


ROUTES = [(ROOT + suffix, oauth, ('GET',)) for suffix in ('connect', 'callback')]
