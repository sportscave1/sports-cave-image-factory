"""Real disposable SQL: historical completion wins over new matching failures."""
from copy import deepcopy
import pytest
import prodigi_preparation as prep
import orders_completed_guard as guard
from test_auto_editions_jobs import database
from test_prodigi_preparation import store,value,offline


@pytest.fixture
def ledger(store):
    with store() as conn,conn.cursor() as q:
        q.execute('CREATE TABLE edition_orders(id bigint PRIMARY KEY,shopify_order_id text,shopify_line_item_id text,edition_number int,allocation_valid boolean,invalidated_at timestamptz)')
        q.execute('CREATE TABLE prodigi_dispatch_rows(row_id text PRIMARY KEY,shopify_order_id text,shopify_line_item_id text,edition_number int,prodigi_status text,date_sent_to_prodigi text,submitted_at timestamptz)')
        q.execute("INSERT INTO edition_orders VALUES(1,'gid://shopify/Order/123','456',12,true,NULL)")
        q.execute("INSERT INTO prodigi_dispatch_rows VALUES('edition-order|1','123','gid://shopify/LineItem/456',12,'Complete','2026-10-26','2026-10-26T00:02:21Z')")
    return store


def test_completed_dispatch_never_reaches_artwork_preparation_or_matching(ledger,monkeypatch):
    monkeypatch.setattr(prep,'preparation_snapshot',lambda *a:pytest.fail('Completed item must not render or match'))
    result=prep.request({'id':'owner'},1)
    assert result['status']=='Complete' and result['historical_completion']['sent_date']=='2026-10-26'
    assert prep.read(1) is None


def test_request_archives_false_matching_failure_and_resolves_its_notice(ledger,monkeypatch):
    pending=value();pending.update(status='Needs review',last_failure=dict(stage='supplier_match',message='No exact historical line'))
    with ledger() as conn,conn.cursor() as q:
        # Insert directly to reproduce an older release's stale failure.
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',__import__('json').dumps(pending)))
        q.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare_failure:1','{\"active\":true,\"last_failure\":{\"stage\":\"request\"}}')")
    monkeypatch.setattr(prep,'preparation_snapshot',lambda *a:pytest.fail('No new preparation'))
    assert prep.request({'id':'owner'},1)['status']=='Complete'
    saved=prep.read(1)
    assert saved['historical_completion']['suppressed_matching_failure']==pending['last_failure']
    assert saved['snapshot']==pending['snapshot'] and saved['history']==pending['history']
    with ledger() as conn,conn.cursor() as q:
        q.execute("SELECT value->>'active' AS active FROM app_settings WHERE key='prodigi_prepare_failure:1'")
        assert q.fetchone()['active']=='false'


def test_completion_recorded_during_failed_request_does_not_create_a_failure(ledger,monkeypatch):
    def fail(*a):raise ValueError('No exact supplier match')
    monkeypatch.setattr(prep,'_request',fail)
    assert prep.request({'id':'owner'},1)['status']=='Complete'
    assert prep.request_failure(1) is None


def test_inflight_worker_matching_failure_cannot_overwrite_completed_history(ledger):
    old=value()
    with ledger() as conn,conn.cursor() as q:prep.save(q,old)
    failed=deepcopy(old);failed.update(status='Needs review',last_failure=dict(stage='supplier_match',message='Match failed'))
    with ledger() as conn,conn.cursor() as q:assert prep.save(q,failed,expected=old)
    saved=prep.read(1)
    assert saved['status']=='Complete' and saved['historical_completion']['policy']==guard.POLICY
    assert saved['snapshot']==old['snapshot'] and not saved.get('write_intent')


@pytest.mark.parametrize('change',[
    "UPDATE prodigi_dispatch_rows SET shopify_order_id='other'",
    "UPDATE prodigi_dispatch_rows SET shopify_line_item_id='other'",
    'UPDATE prodigi_dispatch_rows SET edition_number=99',
    "UPDATE prodigi_dispatch_rows SET prodigi_status='Pending'",
    'UPDATE edition_orders SET allocation_valid=false',
    'UPDATE edition_orders SET invalidated_at=now()',
])
def test_other_units_nonterminal_and_invalid_allocations_are_not_marked_complete(ledger,change):
    with ledger() as conn,conn.cursor() as q:
        q.execute(change)
        assert guard.lookup(q,1) is None


@pytest.mark.parametrize('receipt',[
    {'submission':{'confirmed':True}}, {'write_intent':True},
    {'api_artwork':{'phase':'patch_intent'}}, {'browser':{'started':True}},
])
def test_guard_retains_real_supplier_issues_and_uncertain_writes(ledger,receipt):
    current=value();current.update(status='Needs review',message='Real supplier production issue',**receipt)
    with ledger() as conn,conn.cursor() as q:prep.save(q,current)
    before=deepcopy(current)
    assert guard.request_result(ledger,1)==before
    assert prep.read(1)==before


def test_header_cannot_show_late_matching_failure_over_completed_dispatch(ledger,monkeypatch):
    import json
    import orders_companion_header as header
    failure=dict(allocation_id=1,status='Needs review',active=True,
        last_failure={'stage':'supplier_match'},snapshot={'order_reference':'#OLD1'})
    with ledger() as conn,conn.cursor() as q:
        q.execute('CREATE TABLE shopify_orders(shopify_order_id text,financial_status text,raw_json jsonb)')
        q.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare_failure:1',json.dumps(failure)))
    result=header.snapshot(ledger)
    assert not result.get('unavailable') and result['waiting']==0
    assert result['jobs'][0]['label']=='Complete' and not result['jobs'][0]['can_restart']
    with ledger() as conn,conn.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key='prodigi_prepare_failure:1'")
        assert q.fetchone()['value']==failure


def test_grid_projects_historical_completion_without_erasing_failure_audit():
    import orders_prodigi_grid as grid
    saved=value();saved.update(status='Needs review',last_failure={'stage':'supplier_match','message':'Old mismatch'})
    before=deepcopy(saved)
    result=grid.review(saved,dict(edition_order_id=1,prodigi='Complete'),'')
    assert result['status']=='Complete' and not result['has_error'] and not result['can_restart']
    assert saved==before
