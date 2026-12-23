"""Owner's daily Blog Ideas delivery. Store the winner and desktop job in one transaction."""
from datetime import datetime, timedelta
import re

import pinterest_api as pins
import seo_blog_ideas as ideas
import seo_sales_queue as queue
import seo_sales_shopify as shop
from seo_sales_blog import Review
from sports_sales_calendar import sydney_date

COOLDOWN = 90
CONTEXT = dict(ideas.CONTEXT, operation='daily_context')
HISTORY = """query JournalHistory($id:ID!, $after:String) {
  blog(id:$id) {
    articles(first:50,after:$after) {
      nodes {title handle publishedAt createdAt body edition:metafield(namespace:"sc_companion",key:"edition"){value reference{... on Product{handle}}}}
      pageInfo {hasNextPage endCursor}
    }
  }
}"""


def journal():
    """Shopify is authoritative even for stories created outside SEO Companion."""
    rows = []
    after = None
    while True:
        try:
            page = shop.gql(HISTORY, id=shop.BLOG, after=after)['blog']['articles']
            for article in page['nodes']:
                edition = article['edition'] or {}
                handle = (edition.get('reference') or {}).get('handle')
                handles = [handle] if handle else re.findall(r'/products/([\w-]+)', article['body'] or '')
                stamp = article['publishedAt'] or article['createdAt']
                rows.append(dict(title=article['title'], handles=handles, gid=edition.get('value'),
                                 day=sydney_date(datetime.fromisoformat(stamp.replace('Z', '+00:00')))))
            if not page['pageInfo']['hasNextPage']:
                return rows
            cursor = page['pageInfo']['endCursor']
            if not cursor or cursor == after:
                raise ValueError
            after = cursor
        except Exception:
            raise Review('Unable to verify Shopify Journal history. Retry before selecting a topic.') from None


def _jobs(cur):
    cur.execute("""SELECT value->'idea'->>'title' AS title, value->'idea'->>'question' AS question,
                   value->'copy'->>'headline' AS headline, value->>'product_handle' AS handle,
                   value->>'gid' AS gid, value->>'shopify_verified_at' AS verified,
                   value->>'step' AS step, updated_at FROM app_settings
                   WHERE key LIKE %s AND NOT (value ? 'repair' OR value ? 'refresh')
                   ORDER BY updated_at DESC""", (queue.PREFIX+'%',))
    for row in cur.fetchall():
        stamp = datetime.fromisoformat(row['verified']) if row['verified'] else row['updated_at']
        yield dict(title=row['title'], question=row['question'], headline=row['headline'],
                   handles=[row['handle']] if row['handle'] else [], gid=row['gid'],
                   day=sydney_date(stamp) if row['step'] == 'done' else None)


def _history(cur, state, articles):
    return (list(_jobs(cur)) + articles + state.get('current', {}).get('ideas', [])
            + state.get('exclusions', []) + [dict(title=t) for t in ideas._project_titles(cur)])


def _terms(title):
    return set(ideas._identity(title).split()) - {
        'a', 'an', 'the', 'for', 'of', 'at', 'and', 'to', 'on', 'in', 'is', 'your', 'how', 's', 'with'
    }


def _topics(row):
    return [row[k] for k in ('title', 'question', 'headline') if row.get(k)]


def _recent(row, today):
    return row.get('day') is None or row['day'] > today - timedelta(days=COOLDOWN)


def check(history, today, product, *topics):
    avoid = []
    candidates = [_terms(t) for t in topics]
    for row in history:
        if product['id'] == row.get('gid') or product['handle'] in row.get('handles', []):
            if _recent(row, today):
                raise Review('This edition is queued or was featured within 90 days. Choose another product.')
            avoid.extend(_topics(row))
        for old in _topics(row):
            terms = _terms(old)
            if any(t == terms or (len(t & terms) >= 3 and len(t & terms) >= .8 * max(len(t), len(terms)))
                   for t in candidates):
                raise Review('Repeated Journal topic or reader question. Choose a different angle.')
    return list(dict.fromkeys(avoid))[:12]


def check_before_publish(job):
    """Check again after creative work, before reserving the first Shopify create."""
    check(journal(), sydney_date(), dict(id=job['gid'], handle=job['product_handle']),
          job['copy']['headline'], job['idea']['title'], job['idea']['question'])


def _distribution(cur, user):
    mode = pins.mode(cur)
    account = queue._setting(cur, pins.ACCOUNT)
    ready = (pins.permitted(user) and account.get('mode') == mode and account.get('mapping')
             and not account.get('attention') and (mode == 'trial' or account.get('enabled')))
    return mode, bool(ready)


def _context(today, user):
    articles = journal()
    with queue.connect() as conn, conn.cursor() as cur:
        state = ideas._read(cur)
        history = _history(cur, state, articles)
        mode, ready = _distribution(cur, user)
        status = queue.header(queue._setting(cur, queue.KEY), history=False)
    return dict(destination='seo_blog', date=str(today), current=state.get('current') or {},
                distribution=mode if ready else 'hold',
                enabled=status['enabled'], desktop_online=status['online'], cooldown_days=COOLDOWN,
                topics=list(dict.fromkeys(t for row in history for t in _topics(row))),
                featured=sorted({h for row in history for h in row.get('handles', [])}),
                unavailable=sorted({h for row in history if _recent(row, today) for h in row.get('handles', [])}))


def _replay(previous, batch):
    if previous.get('date', '') < batch['date']:
        return False
    if previous.get('job_id') and all(previous.get(k) == v for k, v in batch.items()):
        return True
    raise Review('A different Blog delivery is already saved for this date.')


def deliver_daily(edition, claims):
    if not claims:
        raise PermissionError
    user = queue.authorize(dict(owner=claims['sub'], session=claims['version']))
    today = sydney_date()
    if edition == CONTEXT:
        return _context(today, user)
    batch = ideas._validate(edition, today)
    idea, = batch['ideas']
    if '/products/' not in idea['target_url']:
        raise Review('Daily ideas require one direct product page.')
    previous = ideas.current() or {}
    if _replay(previous, batch):
        return dict(destination='seo_blog', current=previous)

    # No Shopify calls under the desktop queue's lock.
    try:
        product, _ = shop.select(idea, promotion=True)
    except Review:
        raise
    except Exception:
        raise Review('Unable to verify the edition. Check Shopify access and retry.') from None
    articles = journal()
    with queue.locked() as (cur, status):
        cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES (%s,'{}'::jsonb,now())
                       ON CONFLICT (key) DO NOTHING""", (ideas.KEY,))
        state = ideas._read(cur, lock=True)
        previous = state.get('current') or {}
        if _replay(previous, batch):
            return dict(destination='seo_blog', current=previous)
        if sydney_date() != today:
            raise Review('Sydney date changed. Refresh daily context.')
        if not status['enabled']:
            raise Review('SEO Companion is paused. No daily delivery was queued.')
        history = _history(cur, state, articles)
        avoid = check(history, today, product, idea['title'], idea['question'])
        mode, ready = _distribution(cur, user)
        job = queue.new_publication(user, idea, trial=mode == 'trial', hold=not ready)
        if queue._setting(cur, queue.PREFIX + job['id']):
            raise Review('This story has already been queued.')
        job.update(daily_date=batch['date'], email_trigger='shopify', journal_text_version=1,
                   gid=product['id'], product_handle=product['handle'],
                   avoid=list(dict.fromkeys(avoid + [a['title'] for a in articles[-8:]])))
        queue.put(cur, status, job)
        batch.update(job_id=job['id'], email_trigger='shopify', distribution=mode if ready else 'hold')
        excluded = [dict(title=r['title'], question=r['question']) for r in previous.get('ideas', [])]
        queue._put(cur, ideas.KEY, dict(current=batch, exclusions=(excluded + state.get('exclusions', []))[:60]))
    return dict(destination='seo_blog', current=batch)
