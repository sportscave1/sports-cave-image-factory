"""Daily delivery tests using a disposable DB and synthetic Shopify history."""
from datetime import timedelta
from unittest.mock import Mock

import pytest

import seo_daily_journal as daily
import seo_blog_ideas as ideas
import seo_sales_queue as q
from tests.test_auto_editions_jobs import database  # noqa: F401
from tests.test_seo_blog_ideas import stored, FRIDAY, row, edition  # noqa: F401

DAY = FRIDAY + timedelta(days=1)
OWNER = dict(sub='owner', version='1')


def submission(name='Warne', **changes):
    target = 'https://sportscaveshop.com/products/' + name.lower()
    return dict(edition(dict(row(name), target_url=target, **changes), day=DAY), operation='daily')


@pytest.fixture
def ready(stored, monkeypatch):
    monkeypatch.setattr(daily, 'sydney_date', lambda stamp=None: stamp.date() if stamp else DAY)
    monkeypatch.setattr(q, 'connect', ideas.connect)
    monkeypatch.setattr(q.os_accounts.DEFAULT_STORE, 'get_user', lambda uid: dict(id=uid, session_version=1))
    monkeypatch.setattr(q, 'permitted', lambda user: True)
    monkeypatch.setattr(daily.pins, 'permitted', lambda user: True)
    monkeypatch.setattr(daily.pins, 'mode', lambda cur: 'trial')
    monkeypatch.setattr(daily.shop, 'select', lambda idea, *, promotion: (dict(id='product1', handle='warne'), 'ref'))
    monkeypatch.setattr(daily, 'journal', lambda: [])
    q._put(stored, daily.pins.ACCOUNT, dict(mode='trial', mapping={'Cricket': 'test'}))
    return stored


def test_daily_atomic_replay_and_pending_exclusions(ready, monkeypatch):
    data = submission()
    first = ideas.deliver(data, OWNER)
    assert first['current']['distribution'] == 'trial'
    job = q._setting(ready, q.PREFIX + first['current']['job_id'])
    assert job['publish'] and job['product_destination'] and job['email_on_publish']
    assert job['distribution'] == 'trial' and not job['hold_distribution'] and job['step'] == 'prepare'
    monkeypatch.setattr(daily.shop, 'select', Mock(side_effect=AssertionError))
    assert first == ideas.deliver(data, OWNER)
    with pytest.raises(ValueError, match='different'):
        ideas.deliver(submission('Smith'), OWNER)
    ctx = ideas.deliver(daily.CONTEXT, OWNER)
    assert ctx['unavailable'] == ['warne'] and row()['question'] in ctx['topics']
    assert len(q._setting(ready, q.KEY)['pending']) == 1


def test_authority_paused_closed_and_rollback(ready, monkeypatch):
    with pytest.raises(PermissionError):
        ideas.deliver(submission())
    with pytest.raises(q.Review, match='session'):
        ideas.deliver(submission(), dict(OWNER, version='2'))
    with pytest.raises(ValueError, match='exactly one'):
        ideas.deliver(dict(submission(), ideas=[]), OWNER)
    with pytest.raises(ValueError, match='direct product'):
        ideas.deliver(dict(submission(), ideas=[row()]), OWNER)
    q._put(ready, q.KEY, dict(enabled=False, pending=[]))
    with pytest.raises(q.Review, match='paused'):
        ideas.deliver(submission(), OWNER)
    q._put(ready, q.KEY, dict(enabled=True, pending=[]))
    with monkeypatch.context() as m:
        m.setattr(daily.shop, 'select', Mock(side_effect=daily.shop.ClosedEdition('closed')))
        with pytest.raises(q.Review, match='closed'):
            ideas.deliver(submission(), OWNER)
    original = q._put

    def fail(cur, key, value):
        if key == ideas.KEY:
            raise RuntimeError
        original(cur, key, value)

    monkeypatch.setattr(q, '_put', fail)
    with pytest.raises(RuntimeError):
        ideas.deliver(submission(), OWNER)
    assert not ideas.current() and not q._setting(ready, q.KEY)['pending']
    assert not q._setting(ready, q.PREFIX + q.identity(row()))


@pytest.mark.parametrize('enabled', [True, False])
def test_live_mode_requires_explicit_enablement(ready, monkeypatch, enabled):
    monkeypatch.setattr(daily.pins, 'mode', lambda cur: 'standard')
    q._put(ready, daily.pins.ACCOUNT, dict(mode='standard', mapping={'Cricket': 'board'}, enabled=enabled))
    receipt = ideas.deliver(submission(), OWNER)['current']
    assert receipt['distribution'] == ('standard' if enabled else 'hold')
    job = q._setting(ready, q.PREFIX + receipt['job_id'])
    assert job['hold_distribution'] is not enabled and job['publish']


def test_repetition_and_product_identity(ready, monkeypatch):
    old = dict(title='Ashes summer at the Gabba', handles=['previous-name'], gid='product1',
               day=DAY-timedelta(days=89))
    monkeypatch.setattr(daily, 'journal', lambda: [old])
    with pytest.raises(q.Review, match='90 days'):
        ideas.deliver(submission(), OWNER)
    old['day'] -= timedelta(days=1)
    with pytest.raises(q.Review, match='Repeated'):
        ideas.deliver(submission(title='The Gabba – Ashes Summer!'), OWNER)
    old['question'] = row()['question']
    with pytest.raises(q.Review, match='Repeated'):
        ideas.deliver(submission(), OWNER)
    del old['question']
    receipt = ideas.deliver(submission(), OWNER)['current']
    job = q._setting(ready, q.PREFIX + receipt['job_id'])
    assert old['title'] in job['avoid']
    with pytest.raises(q.Review, match='Repeated'):
        daily.check_before_publish(dict(job, copy=dict(headline=old['title'])))


def test_shopify_pagination_fallback_and_failure(monkeypatch):
    def page(another):
        article = dict(title='story', edition=None, body='<a href="/products/ashes">art</a>',
                       publishedAt='2026-12-20T15:30:00Z')
        return dict(blog=dict(articles=dict(nodes=[article], pageInfo=dict(hasNextPage=another, endCursor='end'))))
    gql = Mock(side_effect=[page(True), page(False), dict(blog=None)])
    monkeypatch.setattr(daily.shop, 'gql', gql)
    items = daily.journal()
    assert len(items) == 2 and items[0]['handles'] == ['ashes'] and items[0]['day'].day == 21
    assert gql.call_args.kwargs['after'] == 'end'
    with pytest.raises(q.Review, match='history'):
        daily.journal()
