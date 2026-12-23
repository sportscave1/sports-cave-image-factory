"""Synthetic paired desktop, disposable Postgres and Shopify. Never use production."""
import json

import pytest

from tests.test_seo_blog_ideas import row, database  # noqa: F401
import seo_sales_queue as queue
import seo_sales_shopify as shop
import seo_sales_blog as blog
import seo_blog_ideas
from product_upload_staff_queue import digest

COPY = dict(headline='A summer to remember', room=2, tags=['cricket'], alt='Framed cricket portrait',
            story=['Some summers stay with you. The noise of the crowd, the turn, the sudden hush.',
                   'Give that moment a permanent home with the Shane Warne Black frame edition.'],
            slug='the-turn', seo_title='Warne in Black', description='Choose your frame and size.')
PRODUCT = dict(id='gid://shopify/Product/123', handle='warne', title='Shane Warne', productType='Print',
               onlineStoreUrl='https://www.sportscaveshop.com/products/warne', tags=['Cricket'],
               collections=dict(nodes=[dict(title='Cricket', handle='cricket')]))


def edition_product(**changes):
    fields = dict(edition_enabled='true', edition_total='100', edition_next_number='100',
                  edition_status='limited_release', edition_remaining='1', edition_sold_count='99')
    fields.update(changes)
    available = dict(availableForSale=True, price='99', selectedOptions=[
        dict(name='Size', value='Large'), dict(name='Frame', value='Black')])
    return dict(PRODUCT, status='ACTIVE', variants=dict(nodes=[available]),
                editionMetafields=dict(nodes=[dict(key=k, value=v) for k,v in fields.items()]))


@pytest.mark.parametrize('change', [
    dict(edition_enabled='false'), dict(edition_status='archived'), dict(is_sold_out='true'),
    dict(edition_remaining='0'), dict(edition_next_number='101'), dict(edition_next_number='N/A'),
    dict(edition_sold_count='100'), dict(remaining_count='0'), dict(next_edition_number='101'),
    dict(edition_total='200',edition_next_number='101')])
def test_archive_beats_shopify_variant_availability(monkeypatch, change):
    product = edition_product(**change)
    def read(query, **kwargs):
        assert 'editionMetafields:metafields' in query and 'sports_cave' in query
        return dict(productByIdentifier=product)
    monkeypatch.setattr(shop,'gql',read)
    with pytest.raises(shop.ClosedEdition):
        shop.select(dict(target_url=product['onlineStoreUrl']))
    with pytest.raises(shop.ClosedEdition):
        shop.listing(product['handle'],links=True)
    assert shop.listing(product['handle'],promotion=False)==product


def test_last_edition_still_available_and_collection_skips_archives(monkeypatch):
    import ads_product_catalog
    closed = edition_product(edition_status='archived')
    last = dict(edition_product(), handle='next', id='gid://shopify/Product/999',
                onlineStoreUrl='https://www.sportscaveshop.com/products/next')
    def read(query, **kw):
        if query == shop.COLLECTION:
            return dict(collectionByIdentifier=dict(products=dict(nodes=[closed,last])))
        return dict(productByIdentifier=last if kw['handle']=='next' else closed)
    monkeypatch.setattr(shop,'gql',read)
    monkeypatch.setattr(ads_product_catalog,'verify_live_black_frame_variant',
                        lambda gid,handle:dict(original_black_image_url='fixture'))
    assert not shop.edition_open(PRODUCT)
    assert shop.select(dict(target_url='https://www.sportscaveshop.com/collections/cricket',
                            title='Test',question='Cricket')) == (last,'fixture')


def test_closed_edition_cannot_reach_campaign_review_or_dispatch(monkeypatch):
    import crm_campaign_send
    import crm_buyer_segments
    doc = dict(campaign_key='sc_journal_product_fixture',content=dict(cta_url=PRODUCT['onlineStoreUrl']),
               shopify_segment_ids=['gid://shopify/Segment/123'])
    monkeypatch.setattr(shop,'gql',lambda *a,**kw:dict(productByIdentifier=edition_product(edition_status='archived')))
    with pytest.raises(shop.ClosedEdition):
        crm_campaign_send.review(None,None,dict(document=doc))
    assert crm_buyer_segments.dispatch_exclusions(None,doc,[{'hash':'one'},{'hash':'two'}])=={'one','two'}
    shop.check_journal_destination(dict(campaign_key='other'))


def test_real_status_and_retry(monkeypatch):
    monkeypatch.setattr(queue, '_put', lambda *a: None)
    job = dict(id='a'*32, idea=dict(title='Fixture'))
    state = dict(pending=[], seen=queue.time.time())
    queue.transition(job, 'hero')

    def status(**updates):
        job.update(updates)
        queue.put(None, state, job)
        result, = queue.header(state)['jobs']
        return result

    assert status()['state'] == 'waiting'
    assert status(started=1)['label'] == 'Preparing image brief'
    assert status(sent=True)['label'] == 'Generating framed image'
    assert 'uploading' in status(lease='internal')['label']
    assert status(error='Check the photo')['state'] == 'failed'
    assert status()['detail'] == 'Check the photo'
    assert not queue.header(state, history=False)['jobs']
    assert not state['pending']
    queue.transition(job, 'hero')
    assert status(started=2)['state'] == 'running'
    assert not state['recent']
    state['seen'] = 0
    assert status()['state'] == 'waiting'


def test_handoff():
    prompt, photos = blog.briefs(row(), PRODUCT, 'a'*32)
    assert len(photos) == 3 and all('GLAZING:' in x and 'Resolved on-image copy' not in x for x in photos)
    assert 'Claim your edition' in prompt and 'Warne' in prompt
    assert 'meta_description' in prompt and 'named artwork' in prompt
    assert blog.parse_copy(json.dumps(COPY)) == COPY
    assert 'email_subject' in prompt and 'email_preview' in prompt and 'Do not repeat' in prompt
    pair = dict(COPY, email_subject='Warne and the roar after the turn',
                email_preview='See how the Black frame edition brings that summer home.')
    assert blog.parse_copy(json.dumps(pair)) == pair
    for invalid in ['RE: Test', 'x'*61, 'a b c d e f g h i j', '<html>', 'bad\r\nheader', '{{name}}']:
        assert blog.parse_copy(json.dumps(dict(pair, email_subject=invalid))) == COPY
    assert blog.parse_copy(json.dumps(dict(pair, email_preview=pair['email_subject']))) == COPY
    assert blog.parse_copy(json.dumps(dict(pair, email_preview='x'*90))) == COPY
    with pytest.raises(blog.Review):
        blog.parse_copy(json.dumps(dict(COPY, headline='<script>bad</script>')))


@pytest.mark.parametrize('trial, daily', [(False, False), (True, False), (True, True)])
def test_retry_after_lost_response(database, monkeypatch, trial, daily):
    jobs, sql = database
    token = 'x'*43
    user = {'id':'owner'}
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    sql.execute('CREATE TABLE product_upload_desktop(singleton boolean,token_hash text)')
    sql.execute('INSERT INTO product_upload_desktop VALUES(true,%s)',(digest(token),))
    queue._put(sql, seo_blog_ideas.KEY, dict(current=dict(ideas=[row()])))
    monkeypatch.setattr(queue,'connect',jobs.connect)
    monkeypatch.setattr(queue,'permitted',lambda u: u == user)
    monkeypatch.setattr(queue.os_accounts.DEFAULT_STORE,'get_user',lambda uid:user)
    monkeypatch.setattr(shop,'check',lambda:None)
    monkeypatch.setattr(shop,'select',lambda idea, *, promotion:(PRODUCT,'test') if promotion else None)
    monkeypatch.setattr(shop,'listing',lambda handle, *, links, promotion:PRODUCT if links and promotion else None)
    monkeypatch.setattr(shop,'upload',lambda job,raw:'media')
    with pytest.raises(PermissionError):
        queue.tick('z'*43,dict(action='poll'))
    if trial:
        import pinterest_api as api
        monkeypatch.setattr(api, 'permitted', lambda u: u == user)
        monkeypatch.setattr(api, 'mode', lambda cur: 'trial')
        queue._put(sql, api.ACCOUNT, dict(mode='trial', mapping={'Cricket':'22'}, generation='test'))
    idea = row()
    if daily:
        import seo_daily_journal
        from tests.test_seo_daily_journal import submission, OWNER, DAY
        monkeypatch.setattr(seo_blog_ideas, 'connect', jobs.connect)
        monkeypatch.setattr(seo_daily_journal, 'sydney_date', lambda: DAY)
        monkeypatch.setattr(seo_daily_journal, 'journal', lambda: [])
        queue._put(sql, seo_blog_ideas.KEY, {})
        receipt = seo_blog_ideas.deliver(submission(), OWNER)
        assert receipt == seo_blog_ideas.deliver(submission(), OWNER)
        idea = receipt['current']['ideas'][0]
    else:
        queue.change(user,idea=idea,trial=trial)
        queue.change(user,idea=idea,trial=trial)
    poll = lambda:queue.tick(token,dict(action='poll'))
    assert poll()['active']
    assert queue.dashboard(user)[0]['access'] == 'Shopify ready'
    for step,data in [('copy',json.dumps(COPY).encode()),('hero',b'image')]:
        current = poll()
        assert current['step']==step
        event = dict(id=current['id'],marker=current['marker'])
        if step == 'hero':
            queue.tick(token,dict(event,action='fail'))
            with pytest.raises(blog.Review):
                queue.change(user,retry=event['id'],collect_marker='wrong')
            queue.change(user,retry=event['id'],collect_marker=event['marker'])
            resumed = poll()
            assert resumed['marker']==event['marker'] and resumed['sent']
        else:
            assert queue.tick(token,dict(event,action='permit'))['ok']
        with pytest.raises(ValueError):
            queue.tick(token,dict(event,action='permit'))
        assert queue.tick(token,dict(event,action=step),data)['active']
    saved = []
    indexed = []

    def gql(query,**kwargs):
        if query == shop.FIND:
            return dict(articles=dict(nodes=indexed))
        if query == shop.READY:
            return dict(node=dict(fileStatus='READY', image={'url':'https://cdn.shopify.com/test.webp'}))
        assert query == shop.CREATE
        article = kwargs['article']
        assert article['isPublished'] is True and 'publishDate' not in article
        assert article['handle'] == COPY['slug']
        assert 'SC_SPORT_CRICKET' in article['tags']
        assert article['templateSuffix']=='sc-edition' and article['body'].count('<p>')==2
        assert {m['key'] for m in article['metafields']} == {'title_tag','description_tag','edition','job'}
        saved.append(dict(id='gid://shopify/Article/55', blog=dict(id=shop.BLOG), handle=article['handle'],
                         templateSuffix='sc-edition', isPublished=True, publishedAt='2026-12-22T00:00:00Z', receipt=dict(value=event['id']),
                         product=dict(value=PRODUCT['id'])))
        raise TimeoutError

    monkeypatch.setattr(shop,'gql',gql)
    poll()
    for visible in (False, True):
        if visible:
            indexed.extend(saved)
        queue.change(user,retry=event['id'])
        poll()
    queue.change(user,idea=idea)
    state,rows=queue.dashboard(user)
    assert rows[0]['product_destination'] is True
    assert len(rows)==len(saved)==1 and rows[0]['url'].endswith('/articles/55') and not state['pending']
    with pytest.raises(blog.Review):
        shop.verify(rows[0],dict(saved[0],isPublished=False, publishedAt=None))
    if trial:
        if not daily:
            assert queue.label(rows[0]) == 'Published · Pinterest queued'
        assert len(state['pin_jobs']) == 1
        assert queue._setting(sql,'pinterest:pin:55')['journal_test']
    else:
        assert queue.label(rows[0]) == 'Published · Pinterest on hold'
    if daily:
        assert len(state['email_jobs']) == 1 and not state.get('draft_jobs')
        assert rows[0]['email']['phase'] == 'check'
        item, = queue.header(state)['jobs']
        assert item['milestones'] == 'Blog✓ Pin· Email·'
    else:
        assert 'email' not in rows[0] and not state.get('email_jobs')
    assert '/products/warne' in shop.article_input(rows[0], 'test', PRODUCT)['body']


def test_upload_reuses_file_and_passes_filename_query_to_transport(monkeypatch):
    from io import BytesIO
    from PIL import Image
    job = dict(id='1'*32, copy=COPY)
    name = 'sc-journal-' + job['id'] + '.webp'
    uploaded, files = [], []
    image = BytesIO()
    Image.effect_noise((240, 240), 110).resize((1254, 1254)).save(image, 'PNG')

    def request(document, variables, timeout):
        if document == shop.FILE:
            assert variables == {'query': 'filename:' + name}
            return {'files': {'nodes': files}}, 'test'
        if document == shop.shop.STAGED_UPLOADS_CREATE_MUTATION:
            assert variables['input'][0]['filename'] == name
            target = dict(url='https://example.invalid', resourceUrl='test-file', parameters=[])
            return dict(stagedUploadsCreate=dict(stagedTargets=[target], userErrors=[])), 'test'
        assert document == shop.shop.FILE_CREATE_MUTATION
        entry, = variables['files']
        assert entry['originalSource'] == 'test-file'
        assert entry['duplicateResolutionMode'] == 'RAISE_ERROR'
        files.append(dict(id='gid://shopify/MediaImage/1'))
        return dict(fileCreate=dict(files=files, userErrors=[])), 'test'

    def transfer(url, data, files, timeout):
        filename, stream, mime = files['file']
        assert filename == name and mime == 'image/webp'
        with Image.open(stream) as saved:
            assert saved.format == 'WEBP' and saved.size == (1254, 1254)
        uploaded.append(filename)
        return None

    monkeypatch.setattr(shop.shop, 'graphql_request', request)
    monkeypatch.setattr(shop.shop.requests, 'post', transfer)
    for _ in range(2):
        assert shop.upload(job, image.getvalue()) == 'gid://shopify/MediaImage/1'
    assert uploaded == [name]
