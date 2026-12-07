"""Batch display reads must keep the existing paid-certificate fences."""
import json
import pytest
import certificate_frame_fulfilment as frames
from tests.test_certificate_frame_fulfilment import paid,database


@pytest.mark.parametrize('quantity',[1,25])
def test_frame_query_count_is_constant_and_does_not_call_single_unit_reader(paid,monkeypatch,quantity):
    jobs,cur,raw=paid
    raw['line_items'][0]['quantity']=quantity
    raw['notes']='unrelated-history-'+'z'*100000
    assert frames.ingest_paid(raw,jobs.connect)==quantity
    cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
    cur.execute("SELECT value FROM app_settings WHERE key LIKE %s",(frames.PREFIX+'%',))
    units=[r['value'] for r in cur.fetchall()];queries=[]
    class Cursor:
        def __init__(self,inner):self.inner=inner
        def __enter__(self):self.inner.__enter__();return self
        def __exit__(self,*args):return self.inner.__exit__(*args)
        def execute(self,sql,args=()):
            if sql.lstrip().upper().startswith('SELECT'):queries.append(sql)
            return self.inner.execute(sql,args)
        def fetchall(self):return self.inner.fetchall()
        def fetchone(self):return self.inner.fetchone()
    class Connection:
        def __init__(self):self.inner=jobs.connect()
        def __enter__(self):self.inner.__enter__();return self
        def __exit__(self,*args):return self.inner.__exit__(*args)
        def cursor(self):return Cursor(self.inner.cursor())
    monkeypatch.setattr(frames,'_read',lambda *a:pytest.fail('Display must not read once per unit'))
    rows=frames.merge_rows([],Connection,order_ids=[units[0]['shopify_order_id']],
        unit_ids=[u['id'] for u in units],display_only=True)
    assert len(rows)==quantity
    assert len(queries)==4
    assert all(r['edition_number']==27 for r in rows)
    assert all(not r['product_image_url'] for r in rows)
    cur.execute('SELECT count(*) AS n FROM edition_orders');assert cur.fetchone()['n']==0


def test_batch_validation_rejects_the_same_owner_and_paid_line_changes(paid):
    jobs,cur,raw=paid
    frames.ingest_paid(raw,jobs.connect)
    cur.execute("SELECT value FROM app_settings WHERE key LIKE %s",(frames.PREFIX+'%',))
    unit=cur.fetchone()['value']
    assert len(frames._read_many([unit],jobs.connect))==1
    original=json.loads(json.dumps(raw))
    for patch in ({'customer':{'id':202}},{'refunds':[{}]},{'financial_status':'pending'},{'cancelled_at':'2026-12-07'}):
        changed={**original,**patch}
        cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb WHERE shopify_order_id=%s',
            (json.dumps(changed),unit['shopify_order_id']))
        with pytest.raises(ValueError):frames._read(unit['id'],jobs.connect)
        assert frames._read_many([unit],jobs.connect)==[]


def test_batch_preserves_ambiguous_mirror_rejection(paid):
    jobs,cur,raw=paid
    frames.ingest_paid(raw,jobs.connect)
    cur.execute("SELECT value FROM app_settings WHERE key LIKE %s",(frames.PREFIX+'%',))
    unit=cur.fetchone()['value']
    cur.execute('INSERT INTO shopify_orders VALUES(%s,%s::jsonb)',
        ('legacy-alias/'+unit['shopify_order_id'].rsplit('/',1)[-1],json.dumps(raw)))
    with pytest.raises(ValueError,match='ambiguous'):frames._read(unit['id'],jobs.connect)
    assert frames._read_many([unit],jobs.connect)==[]


def test_batch_keeps_frame_reader_line_id_precedence(paid):
    jobs,cur,raw=paid
    frames.ingest_paid(raw,jobs.connect)
    cur.execute("SELECT value FROM app_settings WHERE key LIKE %s",(frames.PREFIX+'%',))
    unit=cur.fetchone()['value']
    raw['line_items'][0]['shopify_line_item_id']='unused-legacy-alias'
    cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
    assert frames._read(unit['id'],jobs.connect)[0]['id']==unit['id']
    assert frames._read_many([unit],jobs.connect)[0][0]['id']==unit['id']


def test_opened_frame_review_resolves_links_without_changing_compact_row(paid,monkeypatch):
    import orders_display_reads,orders_page,supabase_backend
    jobs,cur,raw=paid
    frames.ingest_paid(raw,jobs.connect)
    cur.execute("SELECT value FROM app_settings WHERE key LIKE %s",(frames.PREFIX+'%',))
    unit=cur.fetchone()['value']
    compact=frames.merge_rows([],jobs.connect,order_ids=[unit['shopify_order_id']],
        unit_ids=[unit['id']],display_only=True)[0]
    assert compact['certificate_pdf_url']==''
    cur.connection=jobs.connect()
    monkeypatch.setattr(supabase_backend,'_run_read_operation',lambda operation,read:(read(cur),{}))
    monkeypatch.setenv('COLLECTOR_VAULT_ASSET_SIGNING_SECRET','synthetic-test-only')
    detail=orders_display_reads.review_row(orders_page._normalise_row(compact))
    assert detail['certificate_pdf_url']
    assert detail['edition_number']==compact['edition_number']==27
    assert compact['certificate_pdf_url']==''
