"""Isolated PGlite queue and mocked OAuth/Shopify. No credentials or external calls."""
import asyncio
import json
import secrets
import time
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from cryptography.fernet import Fernet

import pinterest_api as api
import pinterest_queue as queue
import seo_sales_shopify as shop
from tests.test_auto_editions_jobs import database  # noqa: F401


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv('GOOGLE_TOKEN_ENCRYPTION_KEY', Fernet.generate_key().decode())
    for key in ['PINTEREST_APP_ID', 'PINTEREST_APP_SECRET']:
        monkeypatch.setenv(key, secrets.token_hex(10))
    monkeypatch.setenv('PINTEREST_REDIRECT_URI', api.REDIRECT)
    monkeypatch.delenv('PINTEREST_STANDARD_APPROVED', raising=False)
    monkeypatch.delenv('PINTEREST_CONFIRMED_TRIAL_PIN', raising=False)
    monkeypatch.setattr(api.requests, 'request', Mock(side_effect=AssertionError('unexpected external request')))


@pytest.fixture
def store(database, env, monkeypatch):
    jobs, sql = database
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    for module in (api, queue):
        monkeypatch.setattr(module, 'connect', jobs.connect)
    return sql


def grant():
    return dict(access_token=secrets.token_urlsafe(), refresh_token=secrets.token_urlsafe(),
                scope=','.join(api.SCOPES), expires_in=3600)


def response(data, status=200):
    return SimpleNamespace(status_code=status, headers={}, json=lambda: data)


def test_oauth_refresh_disconnect(store, monkeypatch):
    monkeypatch.setattr(api, '_request_admin', lambda r: {'id': 'owner'})
    monkeypatch.setattr(api, 'permitted', lambda user: True)
    req = SimpleNamespace(cookies={api.sc_auth.AUTH_COOKIE_NAME: secrets.token_hex()},
                          query_params={}, url=SimpleNamespace(path=api.ROOT+'connect'))
    params = parse_qs(urlsplit(api.handshake(req)).query)
    assert params['scope'] == ['boards:read,pins:read,pins:write']
    assert params['redirect_uri'] == [api.REDIRECT]
    req.url.path = api.ROOT+'callback'
    req.query_params = dict(state=params['state'][0], code=secrets.token_hex())
    original = req.cookies
    req.cookies = {api.sc_auth.AUTH_COOKIE_NAME: secrets.token_hex()}
    with pytest.raises(PermissionError):
        api.handshake(req)
    req.cookies = original
    first, second = grant(), grant()
    http = Mock(side_effect=[response(first), response(second)])
    monkeypatch.setattr(api.requests, 'request', http)
    assert api.handshake(req).endswith('connected')
    with pytest.raises(PermissionError):
        api.handshake(req)
    saved = api._setting(store, api.ACCOUNT)
    assert first['access_token'] not in json.dumps(saved) and first['refresh_token'] not in json.dumps(saved)
    assert 'vault' not in queue.dashboard()[0]
    assert saved['mode'] == 'trial' and not saved['enabled']
    saved['expires'] = 0
    api._put(store, api.ACCOUNT, saved)
    assert api.access(saved['generation'])[1] == second['access_token']
    assert http.call_count == 2
    assert http.call_args.args[1] == 'https://api-sandbox.pinterest.com/v5/oauth/token'
    assert http.call_args.kwargs['data']['grant_type'] == 'refresh_token'
    api.disconnect(saved['generation'])
    assert not api._setting(store, api.ACCOUNT)
    with pytest.raises(api.Problem):
        api.access(saved['generation'])


def test_registered_callback_is_terminal(monkeypatch):
    request = SimpleNamespace(url=SimpleNamespace(path=api.ROOT+'callback'))
    for status in ('connected', 'attention'):
        monkeypatch.setattr(api, 'handshake', lambda req: status)
        response = asyncio.run(api.oauth(request))
        assert response.status_code == 200 and 'location' not in response.headers
        assert response.headers['referrer-policy']=='no-referrer'
        assert response.headers['cache-control']=='no-store'
        assert b'Return to Social Media' in response.body


def test_security_and_retries(env, monkeypatch):
    assert api.configured()
    monkeypatch.setenv('PINTEREST_REDIRECT_URI', 'http://example.invalid')
    assert not api.configured()
    assert not api.permitted({})
    for status, retry, ambiguous in [(429, True, False), (500, False, True), (403, False, False)]:
        monkeypatch.setattr(api.requests, 'request', Mock(return_value=response({}, status)))
        with pytest.raises(api.Problem) as e:
            api.call('trial', 'POST', '/pins')
        assert bool(e.value.retry) == retry and e.value.uncertain == ambiguous
    monkeypatch.setattr(api.requests, 'request', Mock(side_effect=requests.ReadTimeout()))
    with pytest.raises(api.Problem) as e:
        api.call('trial', 'POST', '/pins')
    assert e.value.uncertain and not e.value.retry


def test_boards_skip_empty_sandbox_pages(monkeypatch):
    request = Mock(side_effect=[dict(items=[], bookmark='next'), dict(items=[dict(id='42', name='Cricket')])])
    monkeypatch.setattr(api, 'request', request)
    assert api.boards('gen') == {'42': 'Cricket'}
    assert request.call_args.kwargs['params']['bookmark'] == 'next'


@pytest.fixture
def journal(store, monkeypatch):
    job = dict(id='b'*32, file='media', gid='product', handle='test-post', publish=True, step='done',
               url='https://admin.shopify.com/store/sportscave-nb/articles/12',
               copy=dict(headline='Journal', description='A cricket story', alt='Black frame'))
    row = dict(id='gid://shopify/Article/12', receipt=dict(value=job['id']), product=dict(value='product'),
               handle='test-post', title='Journal', tags=['SC_SPORT_CRICKET'], blog=dict(id=shop.BLOG),
               isPublished=True, publishedAt='2026-12-20', templateSuffix='sc-edition',
               image=dict(url='https://cdn.shopify.com/s/files/sc-journal-' + job['id'] + '.webp'))
    api._put(store, queue.SALES+job['id'], job)
    api._put(store, api.ACCOUNT, dict(mode='trial', generation='one', enabled=False, mapping={'Cricket':'42'}))
    monkeypatch.setattr(shop, 'gql', Mock(return_value=dict(article=row)))
    return job, row


def test_trial_preview_duplicate_and_approval(store, journal, monkeypatch):
    job, row = journal
    for bad in [dict(refresh={'id':1}), dict(repair={'id':1}), dict(error='x'), dict(publish=False), dict(step='save')]:
        assert not queue.receipt(dict(job, **bad))
    queue.enqueue(store, job)
    assert not queue.dashboard()[2]
    item, = queue.candidates()
    preview = list(queue.prepare(item, {'Cricket':'42'}))
    payload = preview[1]
    assert payload['media_source']['url'] == row['image']['url']
    assert payload['board_id']=='42' and payload['alt_text']=='Black frame'
    assert payload['link'].startswith('https://www.sportscaveshop.com/blogs/news/test-post?utm_source=pinterest')
    queue.test_pin('one', item, preview)
    with pytest.raises(api.Problem):
        queue.test_pin('one', item, preview)
    fake = Mock(side_effect=[api.Problem('Rate limit', retry=90), {'id':'456'}])
    monkeypatch.setattr(api, 'request', fake)
    assert queue.process_one()
    trial = api._setting(store, api.TRIAL)
    assert trial['status'] == 'queued' and trial['due'] > time.time()
    assert not queue.process_one()
    api._put(store, api.TRIAL, dict(trial, due=0))
    assert queue.process_one()
    assert not queue.process_one()
    assert api._setting(store, api.TRIAL)['pin_url'].endswith('/456/')
    monkeypatch.setenv('PINTEREST_STANDARD_APPROVED', 'true')
    assert api.mode(store)=='trial'
    monkeypatch.setenv('PINTEREST_CONFIRMED_TRIAL_PIN', '456')
    assert api.mode(store)=='standard'
    queue.enqueue(store, job)
    assert not api._setting(store, queue.PREFIX+'12')
    api._put(store, api.ACCOUNT, dict(mode='standard', generation='two', enabled=True, mapping={'Cricket':'42'}))
    queue.enqueue(store, job)
    queue.enqueue(store, job)
    fake.side_effect = [{'id':'789'}, {'all':{'summary_metrics':{'IMPRESSION':12,'SAVE':3,'OUTBOUND_CLICK':2}}}]
    assert queue.process_one()
    key = queue.PREFIX+'12'
    published = api._setting(store, key)
    assert published['pin_id']=='789'
    queue.enqueue(store, job)
    assert not queue.process_one()
    api._put(store, key, dict(published, due=0))
    assert queue.process_one()
    assert api._setting(store, key)['metrics']['OUTBOUND_CLICK']==2


def test_ambiguous_create_no_resend_and_invalid_hero(store, journal, monkeypatch):
    _, row = journal
    item, = queue.candidates()
    mapping = {'Cricket':'42'}
    queue.test_pin('one', item, list(queue.prepare(item, mapping)))
    fake = Mock(side_effect=api.Problem('Unconfirmed', uncertain=True))
    monkeypatch.setattr(api, 'request', fake)
    assert queue.process_one() and not queue.process_one()
    assert api._setting(store, api.TRIAL)['status']=='review'
    with pytest.raises(api.Problem):
        queue.test_pin('one', item, [])
    assert fake.call_count==1
    held = queue.dashboard()[2][0]
    fake.side_effect = None
    fake.return_value = dict(items=[dict(board_id='42', link=held['link'], id='123')])
    queue.reconcile('one', held)
    assert api._setting(store, api.TRIAL)['pin_id']=='123'
    assert fake.call_args.args[1]=='GET'
    row['tags'].append('SC_SPORT_NFL')
    with pytest.raises(api.Problem):
        queue.prepare(item, mapping)
    row['image']['url']='https://example.invalid/logo.jpg'
    with pytest.raises(api.Problem):
        queue.prepare(item, mapping)


def test_legacy_article_uses_only_verified_edition_or_sandbox_selection():
    job = {'gid':'edition', 'product_handle':'duo'}
    product = dict(id='edition', handle='duo', title='The Duo', tags=[],
                   collections={'nodes':[dict(title='Basketball', handle='basketball')]})
    source = Mock()
    source.gql.return_value = dict(productByIdentifier=product)
    assert queue.article_sport([], job, source)=='Basketball'
    product['id']='different'
    with pytest.raises(api.Problem):
        queue.article_sport([], job, source)
    assert queue.article_sport([], job, source, 'Basketball')=='Basketball'
    assert queue.article_sport(['SC_SPORT_NFL'], job, source, 'Basketball')=='NFL'


def test_page_isolated_from_meta(env, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(api, 'permitted', lambda user: True)
    monkeypatch.setattr(queue, 'dashboard', lambda: (dict(generation=None, mode=None), 'trial', []))
    page = AppTest.from_string("""import social_media_page
from tests.community_fixtures import ADMIN, FakeCommunity
social_media_page.render_page(ADMIN, api_factory=FakeCommunity)
""").run()
    page.segmented_control[0].set_value('Pinterest').run()
    assert not page.exception and not page.warning
    assert page.code[0].value == api.REDIRECT
    assert 'Automatic publishing off' in page.caption[0].value
