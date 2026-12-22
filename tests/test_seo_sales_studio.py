from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image

import seo_sales_queue as queue
import seo_sales_shopify as shop
import seo_sales_studio as studio
from seo_sales_blog import briefs, Review
from tests.test_seo_sales import PRODUCT, COPY, row, database  # noqa: F401
from product_upload_staff_queue import digest


def test_same_room():
    assert studio.RAILS in Path('windows-upload-companion/empty-room-worker.js').read_text(encoding='utf8')
    for visual in briefs(row(), PRODUCT, 'a'*32)[1]:
        prompt = studio.plate_brief(visual, True)
        assert 'portrait 62 × 87' in prompt and 'solid deep black' in prompt and 'attached' not in prompt
        assert all(line in prompt for line in visual.splitlines() if line.startswith(('Camera:', 'SCENE:', 'Framing:')))


@pytest.mark.parametrize('action', ['hero', 'refused'])
def test_empty_never_uploaded(monkeypatch, action):
    monkeypatch.setattr(queue, 'authorize', lambda j: None)
    monkeypatch.setattr(shop, 'gql', lambda *a, **k: pytest.fail('unexpected Shopify write'))
    data = BytesIO()
    Image.new('RGB', (1024, 1024), 'grey').save(data, 'PNG')
    job = dict(step='hero')
    queue.run(job, action, data.getvalue())
    assert job['step'] == 'fallback' and 'file' not in job


def test_live_repair_queue(database, monkeypatch):
    db, sql = database
    user = {'id': 'owner'}
    token = 't'*43
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    sql.execute('CREATE TABLE product_upload_desktop(singleton boolean,token_hash text)')
    sql.execute('INSERT INTO product_upload_desktop VALUES(true,%s)', (digest(token),))
    monkeypatch.setattr(queue, 'connect', db.connect)
    monkeypatch.setattr(queue, 'permitted', lambda u: u == user)
    monkeypatch.setattr(queue.os_accounts.DEFAULT_STORE, 'get_user', lambda uid: user)
    queue.queue_refresh(user)
    with queue.locked() as (cur, state):
        for _, receipt, _ in studio.REPAIRS:
            old = queue._setting(cur, queue.PREFIX+receipt)
            old.update(step='done', url='admin', photos=['room']*3, copy=COPY, product='Wall Art',
                       gid=PRODUCT['id'], product_handle=PRODUCT['handle'])
            queue.put(cur, state, old)
        state['pending'] = []
    queue.queue_repairs(user, 0)
    queue.queue_repairs(user, 0)
    queue.queue_repairs(user, 1)
    state, jobs = queue.dashboard(user)
    assert len(state['pending']) == 1
    job = next(j for j in jobs if j.get('repair'))
    target = job['repair']
    original = dict(id=target['article_id'], handle=job['handle'], blog={'id': shop.BLOG},
                    updatedAt=target['updated'], tags=['Original'], body='Story', templateSuffix='sc-edition',
                    receipt={'value': target['receipt']}, product={'value': PRODUCT['id']},
                    image=dict(url='/sc-journal-'+target['receipt']+'.webp', altText='original alt'),
                    isPublished=True, publishedAt='2024-01-01')
    calls = []
    def gql(doc, **kwargs):
        if doc == shop.ORIGINAL:
            return dict(article=original.copy())
        if doc == shop.READY:
            return dict(node=dict(fileStatus='READY', image=dict(url='/sc-journal-'+job['id']+'.webp')))
        assert doc == shop.UPDATE and list(kwargs['article']) == ['image']
        calls.append(kwargs)
        original.update(kwargs['article'])
        raise TimeoutError('lost receipt')
    monkeypatch.setattr(shop, 'gql', gql)
    monkeypatch.setattr(shop, 'check', lambda: None)
    monkeypatch.setattr(shop, 'listing', lambda *a, **kw: PRODUCT)
    monkeypatch.setattr(shop, 'upload', lambda j, data: 'media' if data == b'placed' else pytest.fail())
    monkeypatch.setattr(studio, 'check_wall', shop.repair_target)
    monkeypatch.setattr(studio, 'start', lambda j: j.update(attempts=j.get('attempts', 0)+1, prompt='plate'))
    monkeypatch.setattr(studio, 'transfer', lambda j, a, d: {'first': 2})
    poll = lambda: queue.tick(token, dict(action='poll'))
    assert poll()['active'] and poll()['active']
    for n in range(2):
        step = poll()
        assert step['step'] == 'plate'
        send = lambda a, d=b'': queue.tick(token, dict(action=a, marker=step['marker'], id=step['id']), d)
        assert send('permit')['ok'] and send('plate', b'black')['active']
        step = poll()
        assert step['step'] == 'place' and send('plan')['first'] == 2
        if not n:
            assert send('glass')['active'] and poll()['active']
        else:
            assert send('output', b'placed')['active']
    assert poll() == {}
    queue.change(user, retry=job['id'])
    assert not poll()['active']
    assert original['image']['altText'] == 'original alt' and len(calls) == 1
    assert queue.dashboard(user)[0][queue.ART][target['receipt']] == 'done'
    queue.queue_repairs(user, 1)
    assert len(queue.dashboard(user)[0]['pending']) == 1
    with pytest.raises(Review):
        shop.repair_target(job)
