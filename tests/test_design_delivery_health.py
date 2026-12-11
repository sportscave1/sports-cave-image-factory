from datetime import date, datetime, timedelta, timezone

import design_delivery_health as health
from morning_design_queue import identity

DAY = date(2026, 12, 11)
NOW = datetime(2026, 12, 10, 20, tzinfo=timezone.utc)
ITEM = dict(title='Synthetic collector design')
EDITION = dict(date=str(DAY), design_recommendations=[ITEM], recommendations=[dict(title='News only')])
KEY = identity(str(DAY), 'design_recommendations', ITEM)


def status(jobs=(), *, online=True, enabled=True, edition=EDITION):
    return health.summarize(DAY, edition, dict(enabled=enabled),
                            dict(seen_at=NOW-timedelta(minutes=1 if online else 20)), jobs, NOW)


def job(**changes):
    return dict(dict(id=KEY, stage=5, file_id='', file_rev='', file_path='',
                     message='UNREGISTERED_FILE_REFERENCE', chat_url='https://example.test/saved-chat'), **changes)


def test_published_brief_does_not_hide_failed_artwork():
    result = status([job()])
    assert result['publication_verified'] and not result['ready'] and result['needs_attention']
    assert result['counts']['incomplete'] == 1
    assert result['failures'][0]['reason'] == 'UNREGISTERED_FILE_REFERENCE'


def test_receipt_requires_file_identity_revision_and_path():
    assert not status([job(file_path='/Review/Final.psd')])['ready']
    result = status([job(file_id='id:original', file_rev='r1', file_path='/Review/Final.psd')])
    assert result['ready'] and not result['needs_attention']
    assert result['counts']['delivered'] == 1


def test_detects_missing_ingestion_without_counting_news_as_artwork():
    result = status()
    assert result['counts']['expected'] == 1 and result['counts']['missing'] == 1
    assert result['failures'][0]['id'] == KEY


def test_offline_companion_is_visible_only_when_delivery_remains():
    assert status([job(stage=0)], online=False)['needs_attention']
    assert not status([job(file_id='id:original', file_rev='r1', file_path='/Review/Final.psd')], online=False)['needs_attention']


def test_pending_online_work_is_not_a_failure():
    result = status([job(stage=2, message='')])
    assert not result['ready'] and not result['needs_attention']
    assert result['counts']['active'] == 1
    transferring=status([job(delivery_transfer_active=True)])
    assert transferring['counts']['active']==1 and not transferring['needs_attention']


def test_explicit_user_choices_are_not_retried_or_counted_as_delivery():
    for message, field in [('Cancelled by user.', 'cancelled'), ('Moved to pending by user.', 'deferred')]:
        result = status([job(message=message)])
        assert result['counts'][field] == 1
        assert not result['ready'] and not result['needs_attention'] and not result['failures']


def test_unavailable_status_fails_closed_without_leaking_exception():
    def unavailable():
        raise RuntimeError('private connection details')
    result = health.status(DAY, EDITION, connect=unavailable)
    assert not result['available'] and not result['ready'] and result['needs_attention']
    assert 'private' not in str(result)


def test_artifact_transport_requires_a_fresh_capability_heartbeat():
    args=(DAY,EDITION,dict(enabled=True),dict(seen_at=NOW),[job(stage=0)],NOW)
    old=health.summarize(*args,transfer={})
    assert old['companion_online'] and not old['companion_transfer_ready'] and old['needs_attention']
    live=health.summarize(*args,transfer=dict(version='1.7.80',seen_at=NOW.isoformat(),library_transfer=True))
    assert live['companion_transfer_ready'] and not live['needs_attention']
