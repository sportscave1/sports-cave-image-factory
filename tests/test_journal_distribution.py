"""Synthetic end-to-end Journal queue tests. Only loopback PostgreSQL is used."""
from unittest.mock import Mock

import pytest

import pinterest_api as api
import pinterest_queue as pins
import seo_sales_email as email
import seo_sales_queue as sales
from tests.test_seo_sales_email import ADMIN, SEGMENT, authority, database, post, storefront


@pytest.fixture
def workflow(database, monkeypatch):
    db, sql = database
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    for module in (sales, pins, api):
        monkeypatch.setattr(module, 'connect', db.connect)
    monkeypatch.setattr(sales, 'authorize', lambda job: ADMIN)
    monkeypatch.setattr(sales, 'permitted', lambda user: user == ADMIN)
    monkeypatch.setattr(api, 'permitted', lambda user: user == ADMIN)
    monkeypatch.setattr(api, 'request', Mock(return_value={'id':'10001'}))
    monkeypatch.setattr(email.preparation, 'lookup', Mock(return_value=None))
    monkeypatch.setattr(email.preparation, 'accept', Mock())
    shop, store = authority([]), Mock()
    shop.segments.return_value['nodes'] = [SEGMENT]

    def query(statement, args, one):
        if 'crm_runtime_state' in statement:
            return None
        sql.execute(statement, args)
        return sql.fetchone()
    store.q.side_effect = query

    def submit(mode, *, direct=False):
        job = post(distribution=mode, file='hero', error='', idea={'title':'Cricket'}, product_destination=direct)
        assert 'email' not in job
        row, page = storefront(job, monkeypatch)
        row['tags'] = ['SC_SPORT_CRICKET']
        monkeypatch.setattr(api, 'mode', lambda cur:mode)
        sales._put(sql, api.ACCOUNT, dict(mode=mode, enabled=mode=='standard',
                                         generation='connected', mapping={'Cricket':'22'}))
        with sales.locked() as (cur, state):
            pins.enqueue(cur, job)
            sales.put(cur, state, job)
        return job, page

    def poll(job):
        state = sales._setting(sql, sales.KEY)
        for group in ('pin_jobs','draft_jobs','email_jobs'):
            for row in state.get(group, []):
                row['due'] = 0
        sales._put(sql, sales.KEY, state)
        email.tick(store, shop)
        return sales._setting(sql, sales.PREFIX+job['id'])
    return submit, poll, store, sql


def test_daily_parallel_confirmation_and_completion(workflow):
    submit, poll, store, sql = workflow
    job, _ = submit('trial', direct=True)
    job.update(daily_date='2026-12-23', email_trigger='shopify', shopify_verified_at=sales.now())
    email.start(job)
    with sales.locked() as (cur, state):
        sales.put(cur, state, job)
    current = poll(job)
    assert current['email']['phase'] == 'create' and current['email']['segment'] == 'Cricket Buyers'
    assert current['pinterest']['status'] == 'queued'
    assert pins.process_one()
    current = poll(job)
    assert current['pinterest']['status'] == 'published'
    assert current['email']['phase'] == 'review'
    store.save.assert_called_once()
    with sales.locked() as (cur, state):
        current['email'].update(finished=True, phase='result', sent=True, submitted=3, label='Campaign sent')
        sales.put(cur, state, current)
        assert not state['pin_jobs'] and not state['email_jobs']
        item, = sales.header(state)['jobs']
        assert item['milestones'] == 'Blog✓ Pin✓ Email✓' and item['state'] == 'complete'
        assert item['expires'] > sales.time.time() + 23 * 3600
        current['email'].update(attention=True)
        sales.put(cur, state, current)
        item, = sales.header(state)['jobs']
        assert item['milestones'] == 'Blog✓ Pin✓ Email!' and item['state'] == 'failed'


@pytest.mark.parametrize('mode', ['trial','standard'])
def test_live_page_then_one_pin_then_matched_email(workflow, mode):
    submit, poll, store, sql = workflow
    job, page = submit(mode)
    key = pins.PREFIX + job['url'].split('/')[-1]
    assert 'email' not in poll(job)
    page.status_code = 404
    assert pins.process_one()
    assert 'email' not in poll(job)
    api.request.assert_not_called()
    store.save.assert_not_called()
    page.status_code = 200
    sales._put(sql, key, dict(sales._setting(sql,key), due=0))
    assert pins.process_one()
    assert not pins.process_one()
    assert api.request.call_count == 1
    current = poll(job)
    assert current['pinterest']['pin_id']=='10001'
    assert current['email']['phase']=='create' and current['email']['segment']=='Cricket Buyers'
    assert not sales._setting(sql,sales.KEY)['pin_jobs']
    current = poll(job)
    store.save.assert_called_once()
    assert store.save.call_args.args[2]['shopify_segment_ids']==[SEGMENT['id']]
    if mode == 'trial':
        assert current['email']['phase']=='draft' and current['email']['finished']
        assert not sales._setting(sql,sales.KEY).get('email_jobs')
        result, = sales.header(sales._setting(sql, sales.KEY))['jobs']
        assert result['state'] == 'complete' and 'no email sent' in result['label']
        poll(job)
        email.preparation.lookup.assert_not_called()
        email.preparation.accept.assert_not_called()
    else:
        assert current['email']['phase']=='review'
        assert len(sales._setting(sql,sales.KEY)['email_jobs'])==1
    assert api.request.call_count==1


@pytest.mark.parametrize('fault',['wrong_article','wrong_job','no_id','wrong_mode','review','failed','wrong_sport'])
def test_unverified_pin_never_releases_campaign(workflow, fault):
    submit, poll, store, sql = workflow
    job, _ = submit('standard')
    key = pins.PREFIX+job['url'].split('/')[-1]
    row = dict(sales._setting(sql,key), status='published', sport='Cricket',
               pin_id='88', pin_url='https://www.pinterest.com/pin/88/')
    row.update({'wrong_article':{'article':'666'},'wrong_job':{'source':'another'},
                'wrong_mode':{'mode':'trial'},'no_id':{'pin_id':''},'review':{'status':'review'},
                'failed':{'status':'failed'},'wrong_sport':{'sport':'Football'}}[fault])
    sales._put(sql,key,row)
    current = poll(job)
    result, = sales.header(sales._setting(sql, sales.KEY))['jobs']
    assert result['state'] == 'failed' and result['detail']
    if fault == 'wrong_sport':
        assert current['email']['phase']=='blocked'
    else:
        assert 'email' not in current
    store.save.assert_not_called()
    email.preparation.accept.assert_not_called()


def test_product_links_native_tag_and_independent_trial_draft(workflow):
    submit, poll, store, sql = workflow
    job, _ = submit('trial', direct=True)
    key = pins.PREFIX + job['url'].split('/')[-1]
    url = 'https://www.sportscaveshop.com/products/warne'
    assert pins.process_one()
    payload = api.request.call_args.kwargs['json']
    assert payload['link'] == url+'?utm_source=pinterest&utm_medium=organic_social&utm_campaign=journal&utm_content='+key.split(':')[-1]
    assert payload['description'].endswith('#Cricket')
    assert poll(job)['email']['phase']=='create'
    # Only exact, eligible Product Pins can be attached. A lost reply is safe to retry.
    api.request.side_effect = [dict(items=[
        dict(id='10001', link=url, is_product=True),
        dict(id='7', link=url, is_product=False),
        dict(id='8', link=url+'-other', is_product=True),
        dict(id='9', link=url.replace('www.', 'wrong.'), is_product=True)
    ], bookmark='next'), dict(items=[dict(id='10', link=url+'?variant=123', is_product=True)]),
        api.Problem('Lost tag reply', uncertain=True), dict(product_tags=[{'pin_id':'10'}])]
    assert pins.process_one()
    saved = sales._setting(sql,key)
    assert saved['status']=='published' and saved['tag_pending'] and saved['tag_candidate']=='10'
    assert not pins.process_one()
    assert poll(job)['email']['phase']=='draft'
    email.preparation.accept.assert_not_called()
    doc = store.save.call_args.args[2]
    assert doc['content']['cta_url']==url and doc['custom_html'].count('href="'+url+'"')==2
    assert '#101012' not in doc['custom_html'] and 'bgcolor="#ffffff"' in doc['custom_html']
    assert 'color:#000000' in doc['custom_html'] and '/blogs/' not in doc['custom_html']
    sales._put(sql,key,dict(saved,due=0))
    assert pins.process_one() and not pins.process_one()
    tagged = sales._setting(sql,key)
    assert tagged['product_pin_id']=='10' and tagged['pin_id']=='10001'
    assert [c.args[2] for c in api.request.call_args_list if c.args[1]=='POST'] == [
        '/pins','/pins/10001/product_tags','/pins/10001/product_tags']
    assert api.request.call_args.kwargs['json']=={'product_tags':[{'pin_id':'10'}]}


@pytest.mark.parametrize('response', [dict(items=[]), api.Problem('No permission', status=403)])
def test_no_product_pin_keeps_confirmed_post_and_analytics(workflow, response):
    submit, poll, store, sql = workflow
    job, _ = submit('standard', direct=True)
    key = pins.PREFIX + job['url'].split('/')[-1]
    assert pins.process_one()
    api.request.side_effect=[response]
    assert pins.process_one() and not pins.process_one()
    saved = sales._setting(sql,key)
    assert saved['status']=='published' and not saved.get('product_pin_id') and not saved['tag_pending']
    assert saved['due'] > 0 and poll(job)['email']['phase']=='create'
    assert api.request.call_count==2


def test_archived_after_shopify_holds_pin_and_email(workflow, monkeypatch):
    import seo_sales_shopify as shop
    submit, poll, store, sql = workflow
    job, _ = submit('trial', direct=True)
    monkeypatch.setattr(shop, 'listing', Mock(side_effect=shop.ClosedEdition('Edition closed')))
    assert pins.process_one() and not pins.process_one()
    saved = poll(job)
    assert saved['pinterest']['status']=='failed' and 'Edition closed' in saved['pinterest']['note']
    assert 'email' not in saved and saved['step']=='done'
    api.request.assert_not_called()
    store.save.assert_not_called()


def test_changed_edition_blocks_wrong_product_links(workflow, monkeypatch):
    import seo_sales_shopify as shop
    submit, poll, store, sql = workflow
    job, _ = submit('trial', direct=True)
    monkeypatch.setattr(shop, 'listing', lambda h: dict(id='different', handle=h))
    assert pins.process_one()
    assert 'email' not in poll(job)
    api.request.assert_not_called()
    store.save.assert_not_called()


def test_relevant_topics_only():
    copy = dict(description='The winning pass.', tags=['Wayne Gretzky', '1987 Canada Cup', 'Sale',
                                                       'SC_SPORT_HOCKEY', 'Absent'])
    tags = ['wayne gretzky','1987 Canada Cup','Sale','SC_SPORT_HOCKEY','SC_SUBJECT_WAYNE_GRETZKY',
            'SC_SUBJECT_MARIO_LEMIEUX','SC_INTERNAL_SECRET','SC_LEAGUE_NHL','SC_TEAM_TEAM']
    assert pins.products.description(copy,tags,'Ice Hockey') == (
        'The winning pass. #WayneGretzky #1987CanadaCup #IceHockey #MarioLemieux #NHL')


def test_only_explicit_trial_can_reuse_a_single_board():
    mapping = {'Basketball':'22'}
    assert pins.destination(dict(mode='trial', journal_test=True), mapping, 'Cricket') == '22'
    assert pins.destination(dict(mode='standard', journal_test=True), mapping, 'Cricket') is None
    assert pins.destination(dict(mode='trial'), mapping, 'Cricket') is None


def test_recovery_never_reposts_and_failure_can_resume(workflow):
    submit, poll, store, sql = workflow
    job, _ = submit('trial')
    key = pins.PREFIX+job['url'].split('/')[-1]
    api.request.side_effect = api.Problem('Wrong board')
    assert pins.process_one()
    assert poll(job)['pinterest']['status']=='failed'
    pins.retry_pin(ADMIN, job['id'])
    api.request.side_effect = api.Problem('Uncertain', uncertain=True)
    assert pins.process_one()
    assert poll(job)['pinterest']['status']=='review'
    pins.retry_pin(ADMIN, job['id'])
    assert not pins.process_one()
    held = sales._setting(sql,key)
    api.request.side_effect = None
    api.request.return_value = dict(items=[dict(link=held['link'],board_id=held['board'],id='111')])
    pins.reconcile('connected', held)
    assert poll(job)['email']['phase']=='create'
    assert poll(job)['email']['phase']=='draft'
    assert not sales._setting(sql,api.TRIAL)
    assert not pins.process_one()
    email.preparation.accept.assert_not_called()
