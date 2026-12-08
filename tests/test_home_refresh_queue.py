from pathlib import Path
from urllib.parse import urlparse, parse_qs
from datetime import date
import json
import os

import pytest
from playwright.sync_api import sync_playwright, expect
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient
from test_auto_editions_jobs import database
import home_refresh_queue as refresh


@pytest.fixture
def store(database, monkeypatch):
    db, cur = database
    cur.execute((Path(__file__).parents[1] / 'migrations/20261117150000_morning_design_queue.sql').read_text())
    cur.execute('''CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz);
        CREATE TABLE product_upload_desktop(singleton boolean,actor_id text);
        INSERT INTO product_upload_desktop VALUES(true,'synthetic');
        CREATE TABLE shopify_products(shopify_product_id text PRIMARY KEY,title text,handle text,status text)''')
    for n in range(1, 324):
        cur.execute('INSERT INTO shopify_products VALUES(%s,%s,%s,%s)',
                    ('gid://shopify/Product/'+str(n), f'Design {n:03}', f'design-{n}', 'active' if n<=322 else 'archived'))
    monkeypatch.setattr(refresh, 'connect', db.connect)
    monkeypatch.setattr(refresh, 'companion', lambda: ({str(n) for n in range(1, 212)}, {'state':'ready'}))
    return cur


def test_unverified_pagination_manual_add_and_idempotent_queue(store):
    first = refresh.listing()
    assert first['total'] == 111 and len(first['rows']) == 40
    rows = first['rows'] + refresh.listing(offset=40)['rows'] + refresh.listing(offset=80)['rows']
    assert len({r['product_id'] for r in rows}) == 111
    assert refresh.listing(all_designs=True)['total'] == 322
    assert refresh.listing('Design 001', all_designs=True)['rows'][0]['product_id'] == '1'
    refresh.change('1', 'add')
    assert refresh.listing()['total'] == 112
    store.execute('SELECT count(*) AS n FROM morning_design_jobs')
    assert store.fetchone()['n'] == 0
    assert refresh.change('212','enqueue') == {'added':True,'stage':0}
    assert refresh.change('gid://shopify/Product/212','enqueue') == {'added':False,'stage':0}
    store.execute('SELECT * FROM morning_design_jobs')
    jobs = store.fetchall()
    assert len(jobs) == 1 and jobs[0]['section'] == 'refresh'
    from morning_design_queue import _waiting_prompt
    assert _waiting_prompt(jobs[0]) == jobs[0]['prompt']
    assert 'existing_product_refresh' in jobs[0]['prompt']
    assert 'morning_design_job_id = "'+refresh.job_id('212')+'"' in jobs[0]['prompt']
    assert 'not an artwork quality judgement' in jobs[0]['prompt']
    with pytest.raises(ValueError): refresh.change('323','enqueue')


def test_api_owner_origin_and_validation(monkeypatch):
    import files_upload_api, os_accounts
    monkeypatch.setattr(files_upload_api, '_request_user', lambda *a,**k: {'id':'test'})
    monkeypatch.setattr(os_accounts, 'is_reporting_owner', lambda _: False)
    client = TestClient(Starlette(routes=[Route('/queue',refresh.api,methods=['GET','POST'])]))
    assert client.get('/queue').status_code == 403
    monkeypatch.setattr(os_accounts, 'is_reporting_owner', lambda _: True)
    assert client.post('/queue').status_code == 403
    assert client.post('/queue',headers={'Origin':'https://evil.example'}).status_code == 403
    assert client.get('/queue?offset=-1').status_code == 400
    monkeypatch.setattr(refresh, 'listing', lambda *a: {'rows':[],'total':0})
    assert client.get('/queue').json()['total'] == 0


def test_accepted_daily_shortlist_is_visible_outside_original_seed(store):
    assert refresh.listing()['total'] == 111
    store.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                  (refresh.RECOMMENDATIONS_KEY, json.dumps(dict(
                      date='2026-12-09', candidates=[dict(product_id='1'), dict(product_id='212'),
                                                   dict(product_id='323'), dict(product_id='999')]))))
    refresh.change('2', 'add')
    result = refresh.listing()
    assert result['total'] == 113
    assert refresh.listing('Design 001')['rows'][0]['product_id'] == '1'
    rows = result['rows'] + refresh.listing(offset=40)['rows'] + refresh.listing(offset=80)['rows']
    assert len({row['product_id'] for row in rows}) == 113
    assert '323' not in {row['product_id'] for row in rows}  # Archived.
    assert '999' not in {row['product_id'] for row in rows}  # Not in catalogue.
    store.execute('SELECT count(*) AS n FROM morning_design_jobs')
    assert store.fetchone()['n'] == 0


def test_daily_publication_preserves_saved_recommendations_without_queueing(store, monkeypatch):
    import home_design_refresh as publication
    monkeypatch.setattr(publication, 'connect', refresh.connect)
    days = [date(2026, 12, 9)]
    monkeypatch.setattr(publication, 'sydney_date', lambda: days[0])
    assert refresh.listing()['total'] == 111
    refresh.change('2', 'add')
    # A prior accepted edition predates the durable saved-list handoff.
    store.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                  (publication.KEY, json.dumps(dict(date='2026-12-08', candidates=[dict(product_id='3')]))))
    def edition(pid):
        return json.dumps(dict(date=days[0].isoformat(), candidates=[dict(
            product_id=str(pid), handle=f'design-{pid}', title=f'Design {pid:03}',
            reason='low_conversion', evidence='Separate verified product signals.',
            sessions=40, orders=0, suggestion='Research a stronger authentic competition image.')]))
    publication.publish(edition(1), {'id':'synthetic'})
    publication.publish(edition(1), {'id':'synthetic'})
    days[0] = date(2026, 12, 10)
    publication.publish(edition(4), {'id':'synthetic'})
    store.execute('SELECT value FROM app_settings WHERE key=%s', (refresh.KEY,))
    assert set(store.fetchone()['value']) == {'1', '2', '3', '4'}
    assert refresh.listing('Design 001')['rows'][0]['product_id'] == '1'
    store.execute('SELECT count(*) AS n FROM morning_design_jobs')
    assert store.fetchone()['n'] == 0
    store.execute('SELECT value FROM app_settings WHERE key=%s', (refresh.KEY,))
    before = store.fetchone()['value']
    with pytest.raises(ValueError):
        publication.publish(edition(5).replace('"orders": 0', '"orders": 1'), {'id':'synthetic'})
    store.execute('SELECT value FROM app_settings WHERE key=%s', (refresh.KEY,))
    assert store.fetchone()['value'] == before
    remember = refresh.remember_recommendations
    def interrupted(cur, ids):
        remember(cur, ids)
        raise RuntimeError('Synthetic interrupted publication')
    monkeypatch.setattr(refresh, 'remember_recommendations', interrupted)
    with pytest.raises(RuntimeError, match='interrupted'):
        publication.publish(edition(5), {'id':'synthetic'})
    store.execute('SELECT value FROM app_settings WHERE key=%s', (refresh.KEY,))
    assert store.fetchone()['value'] == before
    store.execute('SELECT value FROM app_settings WHERE key=%s', (publication.KEY,))
    assert store.fetchone()['value']['candidates'][0]['product_id'] == '4'


def test_popup_lazy_bounded_search_and_queue(tmp_path):
    from home_design_refresh import render_html
    html = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+render_html(None)
    calls=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=os.environ.get('HOME_REFRESH_BROWSER_CHANNEL', 'msedge'), headless=True)
        page=browser.new_page(viewport={'width':390,'height':800})
        def route(r):
            if r.request.url=='http://fixture.test/':
                return r.fulfill(body=html,content_type='text/html')
            calls.append(r.request)
            if r.request.method=='POST':return r.fulfill(json={'added':True,'stage':0})
            query=parse_qs(urlparse(r.request.url).query)
            rows=[dict(product_id=str(n),title=f'Design {n} <script>',stage=None) for n in range(40)]
            if query.get('q'):rows=rows[:1]
            return r.fulfill(json={'rows':rows,'total':len(rows),'next_offset':None})
        page.route('**/*',route)
        page.goto('http://fixture.test/')
        assert not calls
        page.get_by_role('button',name='Designs to Refresh').click()
        expect(page.locator('.sc-refresh-list .sc-refresh-row')).to_have_count(40)
        assert page.locator('.sc-refresh-list').evaluate('(e)=>e.scrollHeight>e.clientHeight')
        assert page.evaluate('document.documentElement.scrollWidth') == 390
        page.get_by_role('button',name='Add to queue',exact=True).first.click()
        expect(page.get_by_role('button',name='Queued',exact=True)).to_be_disabled()
        page.get_by_label('Search refresh list').fill('Design 1')
        expect(page.locator('.sc-refresh-list .sc-refresh-row')).to_have_count(1)
        page.get_by_text('Add a design',exact=True).click()
        page.get_by_label('Search all designs').fill('Design 2')
        expect(page.locator('.sc-refresh-picker-list .sc-refresh-row')).to_have_count(1)
        page.get_by_role('button',name='Queue design',exact=True).click()
        expect(page.locator('.sc-refresh-picker-list').get_by_role('button',name='Queued',exact=True)).to_be_disabled()
        assert all('action=enqueue' in request.url for request in calls if request.method == 'POST')
        page.screenshot(path=str(tmp_path/'refresh-mobile.png'))
        page.keyboard.press('Escape')
        expect(page.get_by_role('dialog')).not_to_be_visible()
        browser.close()


def test_inline_script_does_not_resemble_html_tags():
    # DOMPurify strips an entire script containing HTML-like comparison tokens.
    import re
    from home_design_refresh import render_html
    script = render_html(None).split('<script>', 1)[1].split('</script>', 1)[0]
    assert not re.search(r'<[/\w!]', script)


def test_cold_companion_status_is_loading_not_unavailable(monkeypatch):
    import files_upload_api, os_accounts
    monkeypatch.setattr(files_upload_api, '_request_user', lambda *a,**k: {'id':'test'})
    monkeypatch.setattr(os_accounts, 'is_reporting_owner', lambda _: True)
    def warming(*args):
        raise TimeoutError('Snapshot is warming')
    monkeypatch.setattr(refresh, 'listing', warming)
    client = TestClient(Starlette(routes=[Route('/queue',refresh.api,methods=['GET','POST'])]))
    response = client.get('/queue')
    assert response.status_code == 202
    assert response.json()['state'] == 'loading'
    assert response.headers['Retry-After'] == '1'


def test_popup_recovers_cold_cache_and_retains_rows_on_failure():
    from home_design_refresh import render_html
    html = '<!doctype html><meta charset="utf-8">'+render_html(None)
    state = {'calls':0,'fail':False}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('HOME_REFRESH_BROWSER_CHANNEL', 'msedge'), headless=True)
        page = browser.new_page()
        def route(r):
            if r.request.url == 'http://fixture.test/':
                return r.fulfill(body=html,content_type='text/html')
            if parse_qs(urlparse(r.request.url).query).get('status') == ['1']:
                return r.fulfill(json=dict(enabled=True, online=True, jobs={}))
            picker = parse_qs(urlparse(r.request.url).query).get('all') == ['1']
            if not picker:
                state['calls'] += 1
                if state['calls'] == 1:
                    return r.fulfill(status=202,json={'state':'loading'})
                if state['fail']:
                    return r.fulfill(status=503,json={'error':'Temporary refresh failure.'})
            return r.fulfill(json={'rows':[{'product_id':'1','title':'Saved design','stage':None}],
                                  'total':1,'next_offset':None})
        page.route('**/*',route)
        page.goto('http://fixture.test/')
        page.get_by_role('button',name='Designs to Refresh').click()
        expect(page.locator('.sc-refresh-list')).to_contain_text('Saved design')
        assert state['calls'] == 2
        page.get_by_role('button',name='Close designs to refresh').click()
        state['fail'] = True
        page.get_by_role('button',name='Designs to Refresh').click()
        expect(page.locator('[data-list-status]')).to_contain_text('Previous results are still shown')
        expect(page.locator('.sc-refresh-list')).to_contain_text('Saved design')
        page.get_by_text('Add a design',exact=True).click()
        expect(page.locator('.sc-refresh-picker-list')).to_contain_text('Saved design')
        # A successful catalogue request must not mask the refresh-list error.
        expect(page.locator('[data-list-status]')).to_contain_text('Temporary refresh failure')
        expect(page.get_by_role('button',name='Retry refresh list')).to_be_visible()
        state['fail'] = False
        page.get_by_role('button',name='Retry refresh list').click()
        expect(page.get_by_role('button',name='Retry refresh list')).not_to_be_visible()
        expect(page.locator('.sc-refresh-list .sc-refresh-row')).to_have_count(1)
        page.get_by_role('button',name='Close designs to refresh').click()
        # Streamlit periodically replaces the Home HTML, leaving the body-level dialog alive.
        page.evaluate('''() => {const old=document.querySelector('.sc-refresh-open');
            old.replaceWith(old.cloneNode(true));}''')
        page.get_by_role('button',name='Designs to Refresh').click()
        expect(page.get_by_role('dialog')).to_be_visible()
        expect(page.locator('.sc-refresh-list .sc-refresh-row')).to_have_count(1)
        browser.close()


def test_saved_list_survives_companion_outage_and_status_changes(store,monkeypatch):
    assert refresh.listing()['total'] == 111
    def offline():
        raise AssertionError('Saved refresh list must not call companion status')
    monkeypatch.setattr(refresh,'companion',offline)
    assert refresh.listing()['total'] == 111
    assert refresh.listing('Design 212')['rows'][0]['product_id'] == '212'
    refresh.change('1','add')
    assert refresh.listing()['total'] == 112


def test_failed_first_snapshot_does_not_seed_empty_list(store,monkeypatch):
    def cold(): raise TimeoutError('warming')
    monkeypatch.setattr(refresh,'companion',cold)
    with pytest.raises(TimeoutError): refresh.listing()
    store.execute('SELECT value FROM app_settings WHERE key=%s',(refresh.SEED_KEY,))
    assert store.fetchone() is None
    assert refresh.listing(all_designs=True)['total'] == 322


def finished_refresh(store, stage=5):
    from product_upload_dropbox import REVIEW
    refresh.change('212', 'enqueue')
    key = refresh.job_id('212')
    store.execute("""UPDATE morning_design_jobs SET stage=%s,file_id='id:deleted-refresh',file_rev='R1',
        file_path=%s,chat_url='old-chat',message='Old review status' WHERE id=%s""",
        (stage, REVIEW + '/Final.psd', key))
    return key


@pytest.mark.parametrize('stage', [4, 5])
def test_deleted_refresh_can_be_queued_again_with_a_fresh_output_receipt(store, monkeypatch, stage):
    import product_upload_services
    import design_deletion_status
    import morning_design_queue as queue
    from psd_directory import ROOT
    key = finished_refresh(store, stage)
    # The existing product's older PSD must not masquerade as the deleted refresh.
    provider = type('Provider', (), {'metadata_if_present': lambda self, path:
        {'id': 'id:older-live-product'} if path == ROOT + '/Final.psd' else None})()
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: provider)
    monkeypatch.setattr(design_deletion_status, 'snapshot', lambda jobs, posted, **kw:
        dict(deleted=queue._deleted_designs(jobs, posted, exact_live_identity=True), state='ready'))
    displayed = next(row for row in refresh.listing()['rows'] if row['product_id'] == '212')
    assert displayed['can_requeue'] and displayed['stage'] == stage
    store.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
    old = store.fetchone()
    assert refresh.change('212', 'enqueue') == {'added': True, 'stage': 0}
    store.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
    new = store.fetchone()
    assert new['id'] == old['id']
    assert all(not new[field] for field in ('file_id', 'file_rev', 'file_path', 'chat_url', 'message'))
    assert queue._output_key(new) != key and queue._receipt(new) != queue._receipt(old)
    assert 'gid://shopify/Product/212' in new['prompt']
    assert 'existing_product_refresh' in new['prompt']
    assert queue._waiting_prompt(new) == new['prompt']
    assert refresh.change('212', 'enqueue') == {'added': False, 'stage': 0}
    store.execute('SELECT count(*) AS n FROM morning_design_jobs')
    assert store.fetchone()['n'] == 1


@pytest.mark.parametrize('present', ['id', 'review', 'live', 'unavailable'])
def test_refresh_requeue_checks_dropbox_again_and_keeps_existing_output(store, monkeypatch, present):
    import product_upload_services
    from product_upload_dropbox import REVIEW
    from psd_directory import ROOT
    key = finished_refresh(store)
    def metadata(path):
        if present == 'unavailable':
            raise TimeoutError('Dropbox unavailable')
        expected = {'id': 'id:deleted-refresh', 'review': REVIEW + '/Final.psd', 'live': ROOT + '/Final.psd'}[present]
        return {'id': 'id:deleted-refresh'} if path == expected else None
    provider = type('Provider', (), {'metadata_if_present': lambda self, path: metadata(path)})()
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: provider)
    assert refresh.change('212', 'enqueue') == {'added': False, 'stage': 5}
    store.execute('SELECT file_id,stage FROM morning_design_jobs WHERE id=%s', (key,))
    assert store.fetchone() == {'file_id': 'id:deleted-refresh', 'stage': 5}


def test_refresh_requeue_does_not_reset_a_job_changed_during_the_file_check(store, monkeypatch):
    import product_upload_services
    key = finished_refresh(store)
    def metadata(path):
        store.execute('UPDATE morning_design_jobs SET stage=2 WHERE id=%s', (key,))
        return None
    provider = type('Provider', (), {'metadata_if_present': lambda self, path: metadata(path)})()
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: provider)
    assert refresh.change('212', 'enqueue') == {'added': False, 'stage': 2}


def test_popup_reenables_only_the_deleted_finished_design(tmp_path):
    from home_design_refresh import render_html
    html = '<!doctype html><meta charset="utf-8">' + render_html(None)
    posts = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('HOME_REFRESH_BROWSER_CHANNEL', 'msedge'), headless=True)
        page = browser.new_page()
        def route(r):
            if r.request.url == 'http://fixture.test/':
                return r.fulfill(body=html, content_type='text/html')
            if r.request.method == 'POST':
                posts.append(r.request.url)
                return r.fulfill(json={'added': True, 'stage': 0})
            return r.fulfill(json={'rows': [
                dict(product_id='212', title='Deleted Moffat refresh', stage=5, can_requeue=True),
                dict(product_id='213', title='Existing Edwards refresh', stage=4, can_requeue=False),
                dict(product_id='214', title='Running refresh', stage=2, can_requeue=False),
            ], 'total': 3, 'next_offset': None})
        page.route('**/*', route)
        page.goto('http://fixture.test/')
        page.get_by_role('button', name='Designs to Refresh').click()
        expect(page.get_by_role('button', name='Add to queue', exact=True)).to_be_enabled()
        expect(page.get_by_role('button', name='Ready for review', exact=True)).to_be_disabled()
        expect(page.get_by_role('button', name='Generating', exact=True)).to_be_disabled()
        page.get_by_role('button', name='Add to queue', exact=True).click()
        expect(page.get_by_role('button', name='Queued', exact=True)).to_be_disabled()
        assert len(posts) == 1 and 'id=212' in posts[0]
        browser.close()


def test_queue_status_reads_only_requested_jobs_and_reports_pause_and_offline(store, monkeypatch):
    store.execute('ALTER TABLE product_upload_desktop ADD COLUMN seen_at timestamptz')
    refresh.change('212', 'enqueue')
    refresh.change('213', 'enqueue')
    monkeypatch.setattr(refresh, 'catalog', lambda *args: pytest.fail('Status must not load the catalogue'))
    status = refresh.queue_status(['212'])
    assert status == dict(enabled=False, online=False, jobs={refresh.job_id('212'): 0})
    store.execute('UPDATE morning_design_control SET enabled=true')
    store.execute('UPDATE product_upload_desktop SET seen_at=now()')
    assert refresh.queue_status()['enabled'] and refresh.queue_status()['online']
    with pytest.raises(ValueError): refresh.queue_status(['1'] * 41)
    with pytest.raises(ValueError): refresh.queue_status(['invalid'])


def test_enqueue_acknowledges_committed_save_even_when_optional_status_fails(monkeypatch):
    import files_upload_api, os_accounts
    monkeypatch.setattr(files_upload_api, '_request_user', lambda *a, **k: {'id': 'fixture'})
    monkeypatch.setattr(os_accounts, 'is_reporting_owner', lambda _: True)
    saved = []
    monkeypatch.setattr(refresh, 'change', lambda *a: saved.append(a) or dict(added=True, stage=0))
    monkeypatch.setattr(refresh, 'queue_status', lambda *a: (_ for _ in ()).throw(TimeoutError()))
    client = TestClient(Starlette(routes=[Route('/queue', refresh.api, methods=['GET', 'POST'])]))
    result = client.post('/queue?id=212&action=enqueue', headers={'Origin': 'http://testserver'})
    assert result.status_code == 200 and result.json() == dict(added=True, stage=0)
    assert saved == [('212', 'enqueue')]


def test_popup_wakes_after_commit_reports_paused_queue_and_updates_running_stage():
    from home_design_refresh import render_html
    html = '<!doctype html><meta charset="utf-8">' + render_html(None)
    state = dict(stage=None, enabled=False, fail=False)
    key = refresh.job_id('212')
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('HOME_REFRESH_BROWSER_CHANNEL', 'msedge'), headless=True)
        page = browser.new_page()
        def route(r):
            if r.request.url == 'http://fixture.test/':
                return r.fulfill(body=html, content_type='text/html')
            if r.request.url.endswith('/queue-control'):
                state['enabled'] = True
                return r.fulfill(json={'enabled': True})
            params = parse_qs(urlparse(r.request.url).query)
            if r.request.method == 'POST':
                if state['fail']:
                    return r.fulfill(status=503, json={'error': 'Temporary save failure'})
                state['stage'] = 0
                return r.fulfill(json=dict(added=True, stage=0, queue=dict(enabled=False, online=True)))
            if params.get('status') == ['1']:
                return r.fulfill(json=dict(enabled=state['enabled'], online=True,
                    jobs={key: state['stage']} if state['stage'] is not None else {}))
            return r.fulfill(json=dict(rows=[dict(product_id='212', job_id=key, title='Fixture design', stage=None)], total=1, next_offset=None))
        page.route('**/*', route)
        page.goto('http://fixture.test/')
        page.evaluate("window.wakes=0;document.addEventListener('sc-design-edit-queued',()=>window.wakes++)")
        page.get_by_role('button', name='Designs to Refresh').click()
        expect(page.get_by_role('button', name='Play design queue', exact=True)).to_be_visible()
        state['fail'] = True
        page.get_by_role('button', name='Add to queue', exact=True).click()
        expect(page.locator('[data-status]')).to_contain_text('Temporary save failure')
        assert page.evaluate('window.wakes') == 0
        state['fail'] = False
        page.get_by_role('button', name='Add to queue', exact=True).click()
        expect(page.get_by_role('button', name='Queued', exact=True)).to_be_disabled()
        assert page.evaluate('window.wakes') == 1
        expect(page.locator('[data-queue-status]')).to_contain_text('paused')
        page.get_by_role('button', name='Play design queue', exact=True).click()
        expect(page.locator('[data-queue-status]')).to_contain_text('playing')
        state['stage'] = 2
        expect(page.get_by_role('button', name='Generating', exact=True)).to_be_disabled(timeout=6000)
        page.get_by_role('button', name='Close designs to refresh').click()
        browser.close()
