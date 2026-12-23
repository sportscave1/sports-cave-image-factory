"""Exercise the Journal batch through the real queue with disposable Postgres and fake Shopify."""
import json
import pytest

import seo_sales_queue as queue
import seo_sales_shopify as shop
from product_upload_staff_queue import digest
from tests.test_seo_sales import database, COPY, PRODUCT  # noqa: F401


def test_refresh_batch(database, monkeypatch):
    db, sql = database
    token = 't'*43
    owner = {'id': 'owner'}
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    sql.execute('CREATE TABLE product_upload_desktop(singleton boolean,token_hash text)')
    sql.execute('INSERT INTO product_upload_desktop VALUES(true,%s)', (digest(token),))
    monkeypatch.setattr(queue, 'connect', db.connect)
    monkeypatch.setattr(queue, 'permitted', lambda u: u == owner)
    monkeypatch.setattr(queue.os_accounts.DEFAULT_STORE, 'get_user', lambda uid: owner)
    with pytest.raises(PermissionError):
        queue.queue_refresh({})
    queue.queue_refresh(owner)
    queue.queue_refresh(owner)
    state, rows = queue.dashboard(owner)
    assert len(state['pending']) == len(rows) == len(state[queue.REFRESH]) == 30
    assert len({j['handle'] for j in rows}) == 30
    assert not {j['refresh']['article_id'].split('/')[-1] for j in rows} & {
        '635830894899', '635831091507', '635848818995'}
    first = state['pending'][0]['id']
    target = next(j['refresh'] for j in rows if j['id'] == first)
    original = dict(id=target['article_id'], handle=target['handle'], blog={'id': shop.BLOG},
                    updatedAt=target['updated_at'], tags=['Existing'], body='Original story',
                    templateSuffix='', isPublished=True, publishedAt='2024-01-01')
    product = dict(PRODUCT, id=target['product_id'], handle=target['product_handle'])
    monkeypatch.setattr(shop, 'check', lambda: None)
    monkeypatch.setattr(shop, 'select', lambda idea, *, promotion: (product, 'reference') if not promotion else None)
    monkeypatch.setattr(queue, 'briefs', lambda *args: ('prompt', ['room']*3))
    monkeypatch.setattr(shop, 'listing', lambda *a, **k: product)
    monkeypatch.setattr(shop, 'upload', lambda *args: 'media')
    writes = []
    stored = dict(original)

    def gql(document, **kw):
        if document == shop.ORIGINAL:
            assert kw['id'] == original['id']
            return dict(article=stored.copy())
        if document == shop.READY:
            return dict(node=dict(fileStatus='READY', image={'url': 'https://example.invalid/art.webp'}))
        assert document == shop.UPDATE and kw['id'] == original['id']
        changes = kw['article']
        assert not {'handle','blogId','isPublished','publishDate','author'} & changes.keys()
        assert changes['templateSuffix'] == 'sc-edition'
        assert 'Existing' in changes['tags'] and 'SC_SPORT_CRICKET' in changes['tags']
        assert '/products/' + product['handle'] in changes['body']
        assert queue._setting(sql, 'seo-journal:original:' + first) == original
        writes.append(changes)
        stored.update(templateSuffix='sc-edition', receipt={'value': first}, product={'value': product['id']})
        raise TimeoutError

    monkeypatch.setattr(shop, 'gql', gql)
    def poll():
        return queue.tick(token, {'action': 'poll'})
    assert poll()['active']
    for step, data in [('copy', json.dumps(COPY).encode()), ('hero', b'photo')]:
        task = poll()
        assert task['id'] == first and task['step'] == step
        event = dict(id=first, marker=task['marker'])
        assert queue.tick(token, dict(event, action='permit'))['ok']
        assert queue.tick(token, dict(event, action=step), data)['active']
    poll()
    state, rows = queue.dashboard(owner)
    assert len(writes) == 1 and len(state['pending']) == 29
    assert state[queue.REFRESH][first] == 'error'
    job = next(j for j in rows if j['id'] == first)
    assert job['reserved'] and job['handle'] == original['handle']
    assert shop.save(job, lambda: pytest.fail('duplicate')).endswith(original['id'].split('/')[-1])
    assert len(writes) == 1


@pytest.mark.parametrize('change', [dict(isPublished=False), dict(updatedAt='later'),
                                    dict(handle='moved'), dict(templateSuffix='sc-edition'),
                                    dict(receipt={'value': 'other'}), dict(id='wrong')])
def test_refuse_changed_post(monkeypatch, change):
    original = dict(id='article', blog={'id': shop.BLOG}, handle='old', isPublished=True,
                    updatedAt='original', templateSuffix='article')
    original.update(change)
    monkeypatch.setattr(shop, 'gql', lambda *a, **k: {'article': original})
    with pytest.raises(shop.Review):
        shop.check_original(dict(refresh=dict(article_id='article', handle='old', updated_at='original'),
                                 handle='old', id='job', publish=True))
