"""Journal to Email OS. All customers, Shopify calls and provider receipts are synthetic."""
import os
import time
import uuid
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import seo_sales_campaign as campaign
import seo_sales_email as email
import seo_sales_queue as queue
from tests.test_seo_sales import COPY, PRODUCT, database  # noqa: F401
from tests.test_crm import ADMIN
from tests.test_crm_campaign_v2 import authority, profile
from tests.test_crm_send_flow import LIVE, CFG

SEGMENT = dict(id='gid://shopify/Segment/123', name='Cricket Buyers',
               query="products_purchased MATCHES (tag CONTAINS 'SC_SPORT_CRICKET')")
URL = campaign.ORIGIN + '/blogs/news/the-turn'


def post(**overrides):
    job = dict(id=uuid.uuid4().hex, copy=COPY, handle='the-turn', product_handle=PRODUCT['handle'],
               gid=PRODUCT['id'], publish=True, email_on_publish=True, owner=ADMIN['id'], session='1',
               step='done', url='https://admin.shopify.com/store/sportscave-nb/articles/'+str(uuid.uuid4().int))
    job.update(overrides)
    email.start(job)
    return job


def storefront(job, monkeypatch):
    filename = 'sc-journal-'+job['id']+'.webp'
    row = dict(id='gid://shopify/Article/'+job['url'].split('/')[-1], isPublished=True, publishedAt='2026',
               blog=dict(id=campaign.articles.BLOG), handle=job['handle'], receipt=dict(value=job['id']),
               product=dict(value=job['gid']), templateSuffix='sc-edition', title=COPY['headline'],
               image=dict(url='https://cdn.shopify.com/s/files/1/1/articles/'+filename+'?v=55'),
               body=campaign.articles.linked_body(COPY['story'], PRODUCT))
    monkeypatch.setattr(campaign.articles, 'gql', lambda *a, **kw: {'article':row})
    monkeypatch.setattr(campaign.articles, 'listing', lambda h: dict(PRODUCT, tags=['SC_SPORT_CRICKET']))
    page = SimpleNamespace(status_code=200, text=f'<link rel="canonical" href="{URL}"><img src="/{filename}">')
    asset = SimpleNamespace(status_code=200, content=b'\xff\xd8\xff')
    monkeypatch.setattr(campaign.requests, 'get', lambda url, **kw: page if url == URL else asset)
    return row, page


def test_email_inbox_copy_does_not_change_story():
    def content(copy):
        return campaign.document(post(copy=copy), URL, URL+'/image', 'Cricket Buyers',
                                 SEGMENT['id'], 'fixture')['content']
    assert content(COPY)['subject'] == COPY['headline']
    pair = dict(COPY, email_subject='Warne and the sound of summer',
                email_preview='Take a closer look at the Black frame edition.')
    draft = content(pair)
    assert draft['subject'] == pair['email_subject'] and draft['preheader'] == pair['email_preview']
    assert draft['headline'] == COPY['headline']


def test_no_backfill_hidden_updates_or_repairs():
    for changes in (dict(publish=False), dict(email_on_publish=False), dict(step='save'), dict(url=''),
                    dict(refresh={'id':'a'}), dict(repair={'id':'b'})):
        assert 'email' not in post(**changes)


def test_public_page_and_copy_must_match(monkeypatch):
    job = post()
    row, page = storefront(job, monkeypatch)
    url, hero = campaign.live_post(job)
    assert url == URL and hero.endswith('.webp?v=55&width=1000&format=jpg')
    page.text = '<img src="/missing">'
    with pytest.raises(campaign.Pending):
        campaign.live_post(job)
    row['body'] = '<p>Changed</p>'
    with pytest.raises(campaign.Review):
        campaign.live_post(job)
    row['isPublished'] = False
    with pytest.raises(campaign.Review):
        campaign.live_post(job)


def test_uncertain_sport_and_reused_segment_fail_closed(monkeypatch):
    shop, store = authority([]), Mock()
    store.q.return_value = None
    shop.segments.return_value['nodes'] = [SEGMENT]
    for tags in ([], ['SC_SPORT_CRICKET','SC_SPORT_BASKETBALL']):
        monkeypatch.setattr(campaign.articles, 'listing', lambda h: dict(PRODUCT,tags=tags))
        with pytest.raises(campaign.Review):
            campaign.segment(shop, store, post())
    monkeypatch.setattr(campaign.articles, 'listing', lambda h: dict(PRODUCT,tags=['SC_SPORT_CRICKET']))
    assert campaign.segment(shop, store, post()) == (SEGMENT['name'], SEGMENT['id'])
    store.q.return_value = dict(id='different')
    with pytest.raises(campaign.Review):
        campaign.segment(shop, store, post())
    from crm_buyer_segments import selected_definitions
    shop.segment.return_value = dict(SEGMENT, query='all')
    with pytest.raises(ValueError):
        selected_definitions(shop, campaign.document(post(),URL,'hero',SEGMENT['name'],SEGMENT['id'],shop.namespace))


def test_pause_lease_and_retry_email_without_republishing(database, monkeypatch):
    jobs, sql = database
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    monkeypatch.setattr(queue, 'connect', jobs.connect)
    monkeypatch.setattr(queue, 'permitted', lambda user: user == ADMIN)
    job = post()
    store = Mock()
    def query(statement, args, one):
        sql.execute(statement, args)
        return sql.fetchone()
    store.q.side_effect = query
    def current():
        return queue._setting(sql, queue.PREFIX+job['id'])
    with queue.locked() as (cur, state):
        queue.put(cur, state, job)
    queue.change(ADMIN, enabled=False)
    assert not email.tick(store, None)
    queue.change(ADMIN, enabled=True)
    def blocked(*args):
        assert not email.tick(store, None)  # no second claim
        raise campaign.Review('No sport')
    monkeypatch.setattr(email,'advance',blocked)
    assert email.tick(store, None)
    assert current()['email']['phase']=='blocked' and not email.tick(store, None)
    email.retry(ADMIN, job['id'])
    assert current()['email']['id']==job['email']['id'] and current()['step']=='done'
    assert not queue._setting(sql, queue.KEY)['pending']
    monkeypatch.setattr(email,'advance',Mock(side_effect=campaign.Pending()))
    assert email.tick(store, None) and not email.tick(store, None)
    assert current()['email']['attempts']==1 and not current()['email']['finished']


def test_empty_audience_or_changed_draft_never_sent(monkeypatch):
    job = post()
    mail = job['email']
    storefront(job, monkeypatch)
    shop, store = authority([]), Mock()
    store.q.return_value = None
    shop.segments.return_value['nodes'] = [SEGMENT]
    monkeypatch.setattr(queue, 'authorize', lambda j: ADMIN)
    monkeypatch.setattr(email.preparation, 'accept', Mock())
    monkeypatch.setattr(email,'review',Mock(return_value=dict(counts=dict(complete=True,eligible=0))))
    for _ in range(2):
        email.advance(store, shop, job, lambda: True, LIVE)
    title, doc = store.save.call_args.args[1:]
    store.draft.return_value = dict(name=title, document=doc, version=2, archived_at=None)
    with pytest.raises(campaign.Review):
        email.advance(store, shop, job, lambda: True, LIVE)
    store.draft.return_value.update(version=1)
    email.advance(store, shop, job, lambda: True, LIVE)
    assert mail['phase']=='empty' and mail['finished']
    email.preparation.accept.assert_not_called()
    with pytest.raises(ValueError):
        from crm_campaign_send import final_audience
        final_audience(shop, store, dict(doc,shopify_segment_ids=[]))


def test_smart_hold_is_durable_and_rechecks_draft(database, monkeypatch):
    jobs, sql = database
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    monkeypatch.setattr(queue, 'connect', jobs.connect)
    monkeypatch.setattr(queue, 'authorize', lambda job: ADMIN)
    monkeypatch.setattr(queue, 'permitted', lambda user: user == ADMIN)
    job = post()
    shop, store = authority([]), Mock()
    def query(statement, args, one):
        sql.execute(statement, args)
        return sql.fetchone()
    store.q.side_effect = query
    monkeypatch.setattr(email.preparation, 'lookup', Mock(return_value=None))
    monkeypatch.setattr(email.preparation, 'accept', Mock())
    monkeypatch.setattr(campaign, 'delivery_details', lambda *a: (URL, URL+'/hero', SEGMENT['name'], SEGMENT['id']))
    due = int(time.time()) + 3600
    monkeypatch.setattr(email, 'review', Mock(return_value=dict(
        counts=dict(complete=True, eligible=0, excluded=dict(smart_sending=3, local_suppression=1)),
        smart_retry_at=due)))
    with queue.locked() as (cur, state):
        queue.put(cur, state, job)
    assert email.tick(store, shop) and email.tick(store, shop)
    title, doc = store.save.call_args.args[1:]
    store.draft.return_value = dict(name=title, document=doc, version=1, archived_at=None)
    assert email.tick(store, shop)
    item, = queue._setting(sql, queue.KEY)['email_jobs']
    assert item['due'] == due and item['campaign_id'] == job['email']['id']
    assert not email.tick(store, shop)
    queue.change(ADMIN, enabled=False)
    monkeypatch.setattr(time, 'time', lambda: due+1)
    assert not email.tick(store, shop)
    queue.change(ADMIN, enabled=True)
    store.draft.return_value['version'] = 2
    assert email.tick(store, shop)
    assert queue._setting(sql, queue.PREFIX+job['id'])['email']['phase'] == 'blocked'
    email.review.assert_called_once()
    email.preparation.accept.assert_not_called()
    store.save.assert_called_once()


def test_renewed_smart_hold_does_not_roll_over_forever():
    mail = {}
    email.wait_for_smart_sending(mail, time.time()+3600)
    with pytest.raises(campaign.Review):
        email.wait_for_smart_sending(mail, mail['smart_deadline']+1)


@pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1', reason='Disposable PostgreSQL required')
def test_reconcile_later_send_updates_header_without_delivery(monkeypatch):
    from tests.crm_db_fixture import connect, Connection
    from companion_status_payload import payload

    class Cursor:
        def __init__(self, conn): self.conn = conn
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): self.result = self.conn.execute(*args)
        def fetchone(self): return self.result.fetchone()

    monkeypatch.setattr(Connection, 'cursor', lambda conn: Cursor(conn), raising=False)
    monkeypatch.setattr(queue, 'connect', connect)
    forbidden = Mock(side_effect=AssertionError('Status reconciliation cannot send'))
    monkeypatch.setattr(email, 'advance', forbidden)
    monkeypatch.setattr(email.preparation, 'accept', forbidden)
    monkeypatch.setattr('requests.sessions.Session.request', forbidden)
    store = email.CampaignStore(connect)
    store.seed()
    job = post(distribution='trial', daily_date='2026-12-24', email_trigger='shopify',
               shopify_verified_at=queue.now(), product_destination=True,
               pinterest=dict(status='published', label='Pin published'))
    cid = job['email']['id']
    doc = campaign.document(job, URL, URL+'/hero', SEGMENT['name'], SEGMENT['id'], 'fixture')
    store.save(ADMIN, 'Fixture', doc, creation_id=cid, env=LIVE)
    def saved():
        with queue.locked() as (cur, state):
            return queue._setting(cur, queue.PREFIX+job['id'])['email'], state
    with queue.locked() as (cur, state):
        state.update(enabled=False, pending=[], recent=[], email_jobs=[])
        email.stage(job['email'], 'empty', 'Email skipped', 100, finished=True)
        queue.put(cur, state, job)
    email.reconcile(store)
    assert saved()[0]['phase'] == 'empty'
    store.q("""INSERT INTO crm_campaigns(id,name,segment_definition_id,template_id,template_version,status)
               SELECT %s,'Fixture',(SELECT id FROM crm_segment_definitions LIMIT 1),id,version,'SENDING'
               FROM crm_templates LIMIT 1""", (cid,))
    with queue.locked() as (cur, state):
        email.wait_for_smart_sending(job['email'], time.time()+3600)
        queue.put(cur, state, job)
    email.reconcile(store)
    current, state = saved()
    assert current['phase'] == 'sending' and 'smart_retry_at' not in current
    assert state['email_jobs'][0]['sending'] and not state['enabled']
    store.q("""INSERT INTO crm_marketing_sends(campaign_id,idempotency_key,template_id,template_version,
               status,provider_email_id,first_submitted_at)
               SELECT id,gen_random_uuid()::text,template_id,template_version,'ACCEPTED',gen_random_uuid()::text,now()
               FROM crm_campaigns CROSS JOIN generate_series(1,304) WHERE id=%s""", (cid,))
    store.q("UPDATE crm_campaigns SET status='SENT',sent_at=now() WHERE id=%s", (cid,))
    with queue.locked() as (cur, state):
        email.stage(job['email'], 'empty', 'Email skipped', 100, finished=True)
        queue.put(cur, state, job)
    email.reconcile(store)
    current, state = saved()
    assert current['sent'] and current['finished'] and current['submitted'] == 304
    assert not state['email_jobs'] and not state['pending'] and not state['pin_jobs']
    item, = payload(dict(queues=dict(seo=queue.header(state))))['queues']['seo']['jobs']
    assert item['milestones'] == 'Blog✓ Pin✓ Email✓' and item['label'] == 'Email sent · 304 accepted'
    email.reconcile(store)
    assert saved() == (current, state)
    forbidden.assert_not_called()


def test_unconfirmed_or_failed_campaign_never_gets_a_success_tick():
    from crm_campaign_progress import summarize
    for status, counts in [('SENT', {}), ('FAILED', {'FAILED':1}), ('CANCELLED', {}),
                           ('SENDING', {'UNCERTAIN':1}), ('SENT', {'ACCEPTED':2, 'BLOCKED':1})]:
        job = dict(daily_date='2026-12-24', email_trigger='shopify', email=dict(reason='old failure'))
        email.apply_progress(job['email'], summarize(dict(status=status, counts=counts)))
        assert 'reason' not in job['email']
        assert queue.milestones(job)['milestones'].endswith('Email!')


def exercise_smart_hold(store, job, rows, advance):
    from crm_logic import recipient_hash
    from crm_campaign_home_data import rows as home_rows
    from crm_campaign_home import row_html
    store.seed()
    mail = job['email']
    keys = []
    # A staggered sale, a later unsubscribed buyer and an internal test.
    for index, hours, test in [(0, 13, False), (1, 12, False), (2, 2, False), (0, 1, True)]:
        key = str(uuid.uuid4())
        keys.append(key)
        store.q("""INSERT INTO crm_marketing_sends(idempotency_key,template_id,template_version,
                 status,provider_email_id,first_submitted_at,test_send,recipient_hash)
                 SELECT %s,template_id,version,'ACCEPTED',%s,now()-(%s*interval '1 hour'),%s,%s
                 FROM crm_template_versions LIMIT 1""",
                (key, key, hours, test, recipient_hash(rows[index]['email'])))
    advance()
    assert not mail['finished'] and mail['phase'] == 'review'
    assert abs(mail['due'] - time.time() - 4*3600) < 10
    assert not email.preparation.lookup(store, ADMIN, mail['id'])
    assert not store.q('SELECT 1 FROM crm_campaign_snapshots WHERE campaign_id=%s', (mail['id'],))
    with store.db() as conn:
        state = dict(pending=[], enabled=True)
        queue.put(conn, state, job)
        queue._put(conn, queue.KEY, state)
    item = next(r for r in home_rows(store, detail=mail['id']) if str(r['id']) == mail['id'])
    assert 'Waiting' in row_html(item) and 'Smart Sending' in row_html(item)
    store.q("UPDATE crm_marketing_sends SET first_submitted_at=now()-interval '17 hours' WHERE idempotency_key=ANY(%s)", (keys,))


@pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1', reason='Disposable PostgreSQL required')
@pytest.mark.parametrize('direct, daily', [(False, False), (True, False), (True, True)])
def test_durable_send_and_replayed_receipts(monkeypatch, direct, daily):
    from crm_campaign_dispatch import dispatch
    from crm_engine import Engine
    from crm_resend import Config
    from tests.crm_db_fixture import connect
    from tests.test_crm_batch_dispatch import Transport
    monkeypatch.setattr('requests.sessions.Session.request', Mock(side_effect=AssertionError('No external calls')))
    monkeypatch.setattr(queue, 'permitted', lambda u: u==ADMIN)
    monkeypatch.setattr(queue.os_accounts.DEFAULT_STORE, 'get_user', lambda uid: ADMIN)
    store = email.CampaignStore(connect)
    cfg = dict(CFG, email_defaults=store.default_sections(CFG), shared_branding_policy=1)
    monkeypatch.setattr(store, 'render_settings', lambda env: cfg)
    job = post(distribution='standard', product_destination=direct)
    job['pinterest'] = dict(status='published', mode='standard', source=job['id'],
                            article=job['url'].split('/')[-1], sport='Cricket', pin_id='999',
                            pin_url='https://www.pinterest.com/pin/999/')
    if daily:
        job.update(distribution='trial', daily_date='2026-12-23', email_trigger='shopify', journal_text_version=1,
                   pinterest=dict(status='failed', label='Pinterest failed'))
        email.start(job)
        assert 'email' not in job
        job['shopify_verified_at'] = queue.now()
    email.start(job)
    mail = job['email']
    cid = mail['id']
    storefront(job, monkeypatch)
    seed = uuid.uuid4().int % 10000000000
    rows = [profile(seed), profile(seed+1,'NZ'), profile(seed+2,consent='UNSUBSCRIBED'), profile(seed+3)]
    shop = authority(rows)
    shop.segments.return_value['nodes'] = [SEGMENT]
    shop.segment.return_value = SEGMENT
    shop.campaign_member_ids.side_effect = lambda q:{c['id'] for c in rows[:3]}
    def advance():
        email.advance(store, shop, job, lambda: True, LIVE)
    with patch.dict(os.environ, LIVE):
        advance()
        assert mail['phase'] == 'create'
        advance()
        mail['phase'] = 'create'
        advance()
        assert mail['phase'] == 'review'
        editor = store.draft(cid)
        assert editor['version'] == 1 and len(store.history(cid)) == 1
        assert editor['document']['shopify_segment_ids'] == [SEGMENT['id']]
        if daily:
            exercise_smart_hold(store, job, rows, advance)
        advance()
        assert mail['phase'] == 'sending' and mail['total'] == 2
        assert SEGMENT['query'] in shop.campaign_member_ids.call_args.args[0]
        mail['phase'] = 'review'
        advance()
        assert mail['phase'] == 'sending'
        advance()
        assert not mail['finished']
        email.preparation.tick(store, shop, env=LIVE)
        # Simulate the dispatcher's heartbeat on this isolated database.
        store.set_state('campaign-dispatch-completed', dict(completed=queue.now(), enabled=True))
        advance()
        assert mail['label'] == 'Queued · 2 eligible'
        store.q("UPDATE crm_marketing_sends SET due_at=now()-interval '1 second' WHERE campaign_id=%s",(cid,))
        transport = Transport()
        # Production dispatch uses the base worker store, not the editor's CampaignStore.
        from crm_store import Store
        engine = Engine(Store(connect), shop, SimpleNamespace(batch_transport=transport), Config(LIVE))
        dispatch(engine)
        engine.complete_campaigns()
        advance()
        assert mail['finished'] and mail['submitted']==2 and mail['label']=='Campaign sent'
        messages = [m for _, batch in transport.calls for m in batch]
        assert len(messages) == 2
        html = messages[0]['html']
        assert html.index('sc-journal-'+job['id']) < html.index(COPY['headline']) < html.index(COPY['story'][0]) < html.index('Claim your edition')
        assert 'unsubscribe' in html.lower()
        destination = PRODUCT['onlineStoreUrl'] if direct else URL
        if daily:
            plain = messages[0]['text']
            assert plain.count(destination + '?') == 1
            assert COPY['headline'] in plain and COPY['story'][0] in plain
            assert 'utm_medium=email' in plain and 'unsubscribe' in plain.lower()
            assert 'Claim your edition' in plain
        assert html.count('href="'+destination+'?') == 2
        assert editor['document']['custom_html'].count('href="'+destination+'"') == 2
        if direct:
            assert URL not in html and 'utm_medium=email' in html
            assert '#101012' not in editor['document']['custom_html']
            # The shared campaign shell keeps its own palette around the white Journal story.
            image = html.index('sc-journal-'+job['id'])
            story = html[html.rindex('bgcolor=', 0, image):html.index('Claim your edition')]
            assert story.startswith('bgcolor="#ffffff"') and 'color:#000000' in story
            assert '#171717' not in story and 'background:#f7f5ef' not in story
            assert '#171717' in html[:image] and 'background:#f7f5ef' in html[:image]
        else:
            assert '#101012' in html and '#171717' in html
