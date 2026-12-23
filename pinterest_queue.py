"""Journal outbox in the SEO Companion Postgres queue, consumed only by the OS."""
from datetime import datetime, timedelta, timezone
import json
import logging
import re
import threading
import time
from urllib.parse import urlencode, urlsplit

import pinterest_api as api
import pinterest_products as products
from product_sport_tags import MOTOR_CHILDREN, TAGS, classify_product
from seo_companion import _put, _setting, connect, now
from seo_companion_audit import ORIGIN
from seo_sales_queue import PREFIX as SALES

PREFIX = 'pinterest:pin:'
SPORTS = sorted(s for s, tag in TAGS.items() if tag.startswith('SC_SPORT_'))
METRICS = ('IMPRESSION', 'SAVE', 'OUTBOUND_CLICK')
WAKE = threading.Event()
LOG = logging.getLogger(__name__)


def save_mapping(generation, mapping, enabled):
    live = api.boards(generation)
    if any(s not in SPORTS or bid not in live for s, bid in mapping.items()):
        raise api.Problem('The selected board changed. Reload boards.')
    with api.locked() as (cur, account):
        api.check(cur, account, generation)
        if enabled and (not mapping or account['mode'] != 'standard'):
            raise PermissionError
        account.update(mapping=mapping, enabled=enabled)
        _put(cur, api.ACCOUNT, account)


def receipt(job):
    match = re.fullmatch(r'https://admin.shopify.com/store/sportscave-nb/articles/(\d+)', job.get('url', ''))
    if (not match or job.get('error') or job.get('step') != 'done' or job.get('publish') is not True
            or job.get('repair') or job.get('refresh') or not job.get('file')):
        return None
    return dict(article=match[1], source=job['id'], title=job['copy']['headline'],
                created=now(), status='queued', attempts=0, due=0)


def enqueue(cur, job, *, retry=False):
    """Persist the Pin in the same transaction as the new Journal receipt."""
    item = receipt(job)
    mode = job.get('distribution', 'standard')
    account = _setting(cur, api.ACCOUNT)
    if (not item or (job.get('hold_distribution') and not retry)
            or mode != api.mode(cur) or account.get('mode') != mode
            or (mode == 'standard' and not account.get('enabled'))):
        job['pinterest'] = dict(status='blocked', label='Pinterest on hold', percent=0,
                                 note='Check access, connection and publishing settings.')
        return
    item.update(generation=account['generation'], mode=mode, journal_test=mode == 'trial')
    key = PREFIX + item['article']
    cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
                   ON CONFLICT DO NOTHING""", (key, json.dumps(item)))
    cur.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE', (key,))
    existing = cur.fetchone()['value']
    if (existing['source'], existing['mode']) != (job['id'], mode):
        raise api.Problem('Another request already owns this article.')
    if retry and existing['status'] in ('failed', 'queued') and not existing.get('pin_id'):
        _put(cur, key, item)
    job['pinterest'] = dict(status='queued', label='Pinterest queued', percent=5, due=0)


def retry_pin(user, source):
    import seo_sales_queue as sales
    if not sales.permitted(user) or not api.permitted(user) or not re.fullmatch('[a-f0-9]{32}', source):
        raise PermissionError
    with sales.locked() as (cur, state):
        job = _setting(cur, SALES + source)
        if (job.get('pinterest', {}).get('status') not in ('failed','blocked')
                or (job.get('email') and not sales.daily_send(job)) or not receipt(job)):
            return
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (api.ACCOUNT,))
        enqueue(cur, job, retry=True)
        sales.put(cur, state, job)
    WAKE.set()


def candidates():
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT value - 'prompt' - 'ref' - 'photos' - 'studio' AS job FROM app_settings
                       WHERE key LIKE %s AND value->>'step'='done' AND value->>'publish'='true'
                       AND NOT (value ? 'refresh' OR value ? 'repair') ORDER BY updated_at DESC LIMIT 15""",
                    (SALES + '%',))
        return [item for row in cur.fetchall() if (item := receipt(row['job']))]


def article_sport(tags, job, shop, trial_sport=None):
    sports = {s for s in SPORTS if TAGS[s] in tags}
    if not sports and job.get('product_handle'):
        # Older Journal receipts can predate automatic SC_SPORT tagging.
        product = shop.gql(shop.LINK_PRODUCT, handle=job['product_handle']).get('productByIdentifier')
        if product and product['id'] == job['gid'] and product['handle'] == job['product_handle']:
            classified = classify_product(dict(product, collections=product['collections']['nodes']))
            if classified.ready:
                sports = {s for s in SPORTS if TAGS[s] in classified.required_tags}
            if not sports:
                sports = {s for s in SPORTS if TAGS[s] in product.get('tags', [])}
    if sports & MOTOR_CHILDREN:
        sports.discard('Motorsport')
    if 'WWE' in sports:
        sports.discard('Combat')
    if len(sports) == 1:
        return sports.pop()
    if trial_sport in SPORTS and (not sports or trial_sport in sports):
        return trial_sport
    raise api.Problem('No single verified sport. For a Sandbox test, select the article sport before previewing.')


def destination(item, mapping, sport):
    # Only an explicitly selected workflow test can reuse the sole Sandbox board.
    if item.get('journal_test') and item.get('mode') == 'trial' and len(set(mapping.values())) == 1:
        return next(iter(mapping.values()))
    return mapping.get(sport)


def prepare(item, mapping, *, trial_sport=None):
    """Read back the actual published article, not an admin URL or a draft image."""
    import seo_sales_shopify as shop
    with connect() as conn, conn.cursor() as cur:
        job = _setting(cur, SALES + item['source'])
    valid = receipt(job) if job else None
    if not valid or valid['article'] != item['article']:
        raise api.Problem('The original Journal receipt has changed.')
    gid = 'gid://shopify/Article/' + item['article']
    row = shop.gql(shop.ORIGINAL, id=gid).get('article')
    try:
        shop.verify(job, row)
    except shop.Review:
        raise api.Problem('Shopify did not confirm this published article.') from None
    image = row.get('image') or {}
    url = image.get('url', '')
    parsed = urlsplit(url)
    if (row['id'] != gid or not re.fullmatch('[a-z0-9-]+', row['handle'])
            or parsed.scheme != 'https' or parsed.netloc not in ('cdn.shopify.com', 'www.sportscaveshop.com',
                                                               'sportscaveshop.com', 'sportscave-nb.myshopify.com')
            or not parsed.path.endswith('/sc-journal-' + job['id'] + '.webp')):
        raise api.Problem('The article or approved Journal hero no longer matches the receipt.')
    if job.get('distribution'):
        # A Shopify mutation receipt can precede storefront availability.
        from seo_sales_campaign import verify_storefront, Pending
        try:
            verify_storefront(job, row)
        except Pending:
            raise api.Problem('Waiting for the Journal page and hero to go live.', retry=45) from None
        except shop.Review:
            raise api.Problem('The published Journal no longer matches its approved content.') from None
    sport = article_sport(row['tags'], job, shop, trial_sport)
    board = destination(item, mapping, sport)
    if not board:
        raise api.Problem('Map a board for ' + sport + ' first.')
    target = ORIGIN + '/blogs/news/' + row['handle']
    description = job['copy']['description'].strip()[:500]
    if job.get('product_destination'):
        try:
            target = shop.product_url(shop.featured_product(job))
        except shop.ClosedEdition:
            raise api.Problem('Edition closed or unverified. Pinterest and email are on hold.') from None
        except shop.Review:
            raise api.Problem('Check the featured Shopify edition before posting.', retry=60) from None
        description = products.description(job['copy'], row['tags'], sport)
    target += '?' + urlencode(dict(
        utm_source='pinterest', utm_medium='organic_social', utm_campaign='journal', utm_content=item['article']))
    payload = dict(board_id=board, title=row['title'].strip()[:100],
                   description=description,
                   alt_text=(image.get('altText') or job['copy']['alt']).strip()[:500],
                   link=target, media_source=dict(source_type='image_url', url=url))
    if not all(payload.values()):
        raise api.Problem('Check the article title, description and image alt text.')
    return sport, payload


def test_pin(generation, item, preview):
    with api.locked() as (cur, account):
        api.check(cur, account, generation)
        if account['mode'] != 'trial' or _setting(cur, api.TRIAL).get('status') not in (None, 'failed'):
            raise api.Problem('A test is already queued, published or awaiting review.')
        _put(cur, api.TRIAL, dict(item, mode='trial', generation=generation, preview=preview))
    WAKE.set()


def dashboard():
    with connect() as conn, conn.cursor() as cur:
        account = _setting(cur, api.ACCOUNT)
        info = {k: account.get(k) for k in ('generation', 'mode', 'mapping', 'enabled', 'attention', 'board_write')}
        cur.execute("""SELECT value - 'preview' AS item FROM app_settings WHERE key LIKE %s OR key=%s
                       ORDER BY value->>'created' DESC LIMIT 50""", (PREFIX+'%', api.TRIAL))
        return info, api.mode(cur), [row['item'] for row in cur.fetchall()]


def claim():
    with api.locked() as (cur, account):
        if not account or account['mode'] != api.mode(cur):
            return None
        cur.execute("""SELECT key,value FROM app_settings WHERE (key LIKE %s OR key=%s)
            AND value->>'generation'=%s AND value->>'mode'=%s AND value->>'status' IN ('queued','checking','sending','published')
            AND (value->>'due')::double precision <= %s
            ORDER BY (value->>'status'='published'),(value->>'due')::double precision LIMIT 1""",
                    (PREFIX+'%', api.TRIAL, account['generation'], account['mode'], time.time()))
        row = cur.fetchone()
        if not row:
            return None
        key, item = row['key'], row['value']
        if item['status'] == 'sending':
            item.update(status='review', note='Interrupted after reservation. Check Pinterest before any further action.')
        elif item['status'] == 'published':
            if item.get('tag_pending'):
                item.update(tag_attempts=item.get('tag_attempts', 0)+1, due=time.time()+300)
            else:
                item.update(due=time.time()+86400)
        else:
            item.update(status='checking', due=time.time()+180, attempts=item['attempts']+1)
        _put(cur, key, item)
        return key, item, account['mapping']


def after_publish(item):
    item['due'] = time.time()+3600 if item['mode']=='standard' else None
    if urlsplit(item['link']).path.startswith('/products/'):
        item.update(tag_pending=True, tag_status='Checking product', due=0)


def tag_product(key, item):
    """Separate, idempotent work after publication. The email can proceed immediately."""
    def current(cur, account):
        row = _setting(cur, key)
        return (row.get('status') == 'published' and row.get('tag_pending')
                and row.get('pin_id') == item['pin_id'] and row.get('tag_attempts') == item['tag_attempts']
                and row.get('generation') == item['generation'] == account.get('generation'))

    delay = 0
    try:
        candidate = item.get('tag_candidate')
        if not candidate:
            candidate = products.product_pin(item['generation'], item['link'], item['pin_id'])
        if candidate:
            # Reuse the same product ID if Pinterest accepted a tag but the reply was lost.
            with api.locked() as (cur, account):
                if not current(cur, account):
                    return
                api.check(cur, account, item['generation'])
                item['tag_candidate'] = candidate
                _put(cur, key, item)
            products.attach(item, candidate)
            item.update(tag_status='Tagged', product_pin_id=candidate)
        else:
            item.update(tag_status='No matching Product Pin found')
    except api.Problem as exc:
        delay = exc.retry or (60 if exc.uncertain else 0)
        item['tag_status'] = 'Tag not confirmed' if delay else 'Product tag unavailable'
    except Exception:
        delay = 60
        item['tag_status'] = 'Tag check unavailable'
    if delay and item['tag_attempts'] < 3:
        item.update(due=time.time()+max(delay, 60*item['tag_attempts']), tag_status='Retrying product tag')
    else:
        item.update(tag_pending=False, due=time.time()+3600 if item['mode']=='standard' else None)
    with api.locked() as (cur, account):
        if current(cur, account):
            _put(cur, key, item)


def analytics(key, item):
    end = datetime.now(timezone.utc).date()
    params = dict(start_date=str(end-timedelta(days=29)), end_date=str(end),
                  metric_types=','.join(METRICS))
    try:
        result = api.request(item['generation'], 'GET', '/pins/' + item['pin_id'] + '/analytics', params=params)
        totals = (result.get('all') or result['ALL'])['summary_metrics']
        item.update(metrics={k: totals.get(k) for k in METRICS}, measured=str(end), note='')
    except Exception:
        item.update(note='Analytics unavailable. Next check tomorrow.')
    with api.locked() as (cur, _):
        _put(cur, key, item)


def publish(key, item, mapping):
    try:
        manual = item['preview'][0] if key == api.TRIAL else None
        sport, payload = prepare(item, mapping, trial_sport=manual)
        if key == api.TRIAL and item['preview'] != [sport, payload]:
            raise api.Problem('Article or board changed. Preview again.')
        with api.locked() as (cur, account):
            api.check(cur, account, item['generation'])
            current = _setting(cur, key)
            if current['attempts'] != item['attempts'] or current['status'] != 'checking':
                return
            if (destination(item, account['mapping'], sport) != payload['board_id']
                    or (item['mode'] == 'standard' and not account['enabled'])):
                raise api.Problem('Publishing paused or mapping changed.')
            # Commit before POST. Never reclaim this state for a second create.
            item.update(status='sending', sport=sport, board=payload['board_id'], link=payload['link'],
                        due=time.time()+300)
            _put(cur, key, item)
        result = api.request(item['generation'], 'POST', '/pins', json=payload)
        pin = str(result.get('id') or '')
        if not pin.isdigit():
            raise api.Problem('Missing Pin receipt. Check Pinterest.', uncertain=True)
        item.pop('preview', None)
        item.update(status='published', pin_id=pin, pin_url='https://www.pinterest.com/pin/' + pin + '/',
                    published=now(), note='')
        after_publish(item)
    except api.Problem as exc:
        item.update(status='review' if exc.uncertain else 'failed', note=str(exc))
        if exc.retry and not exc.uncertain and item['attempts'] < 5:
            item.update(status='queued', due=time.time()+max(exc.retry, 30*2**item['attempts']))
    except Exception:
        if item['status'] == 'sending':
            item.update(status='review', note='Check Pinterest for a receipt. No automatic resend.')
        else:
            item.update(status='queued' if item['attempts'] < 5 else 'failed',
                        due=time.time()+60*2**item['attempts'], note='Could not verify the Shopify receipt.')
    with api.locked() as (cur, _):
        current = _setting(cur, key)
        if (current.get('attempts') == item['attempts'] and current.get('generation') == item['generation']
                and current.get('status') in ('checking', 'sending', 'review')):
            _put(cur, key, item)


def process_one():
    task = claim()
    if not task:
        return False
    key, item, mapping = task
    if item['status'] == 'published':
        if item.get('tag_pending'):
            tag_product(key, item)
        else:
            analytics(key, item)
    elif item['status'] == 'checking':
        publish(key, item, mapping)
    return True


def reconcile(generation, item):
    """Only recover a matching receipt. Never retry an ambiguous POST."""
    if item['status'] != 'review' or not item.get('board'):
        raise PermissionError
    result = api.request(generation, 'GET', '/boards/' + item['board'] + '/pins', params={'page_size': 100})
    matches = [str(row['id']) for row in result['items'] if row.get('link') == item['link']
               and row.get('board_id') == item['board'] and str(row.get('id', '')).isdigit()]
    if len(matches) != 1:
        raise api.Problem('No unique match on the board. The Pin remains on hold.')
    key = api.TRIAL if item['mode'] == 'trial' and not item.get('journal_test') else PREFIX + item['article']
    with api.locked() as (cur, account):
        api.check(cur, account, generation)
        current = _setting(cur, key)
        if (current['status'] != 'review' or current['mode'] != account['mode']
                or current['link'] != item['link'] or current['board'] != item['board']):
            raise PermissionError
        pin = matches[0]
        current.pop('preview', None)
        current.update(status='published', pin_id=pin, pin_url='https://www.pinterest.com/pin/' + pin + '/',
                       generation=generation, published=now(), note='Recovered from board')
        after_publish(current)
        _put(cur, key, current)


def worker():
    while True:
        wait = 60
        try:
            with connect() as conn, conn.cursor() as cur:
                account = _setting(cur, api.ACCOUNT)
            if account:
                if account['expires'] < time.time()+600:
                    api.access(account['generation'])
                if process_one():
                    wait = 3
            else:
                wait = 300
        except Exception:
            LOG.warning('Pinterest background check deferred.')
        WAKE.wait(wait)
        WAKE.clear()


def start():
    ready = api.configured()
    LOG.info('Pinterest runtime configuration ready=%s', ready)
    if ready:
        threading.Thread(target=worker, name='pinterest-journal', daemon=True).start()
