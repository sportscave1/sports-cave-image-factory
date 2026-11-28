"""Synthetic certificates and disposable SQL only; never supplier writes."""
import io,json,uuid
from copy import deepcopy
from pathlib import Path
import pytest
from PIL import Image,JpegImagePlugin
import certificate_frame_fulfilment as frames
from test_auto_editions_jobs import database

REF='12345678-1234-4234-8234-123456789012'
ORDER='gid://shopify/Order/99'
VARIANT='gid://shopify/ProductVariant/68066069938483'

@pytest.fixture
def paid(database):
    jobs,q=database
    q.execute("CREATE TABLE app_settings(key text primary key,value jsonb,updated_at timestamptz default now()); CREATE TABLE edition_orders(id bigint primary key); CREATE TABLE collector_frame_requests(request_reference text primary key,status text,framed_shopify_order_id text,shopify_customer_id text,frame_variant_id text,frame_product_id text,certificate_row_id bigint,certificate_id text,edition_number int,edition_limit int,artwork_title text,original_shopify_order_id text); CREATE TABLE certificates(id bigint primary key,certificate_id text,shopify_order_id text,shopify_customer_id text,edition_number int,edition_limit int,certificate_pdf_url text,certificate_preview_image_url text); CREATE TABLE shopify_orders(shopify_order_id text primary key,raw_json jsonb)")
    q.execute("INSERT INTO collector_frame_requests VALUES(%s,'ordered',%s,'gid://shopify/Customer/101',%s,'gid://shopify/Product/10332579103027',12,'SC-027',27,100,'Synthetic edition','gid://shopify/Order/44')",(REF,ORDER,VARIANT))
    q.execute("INSERT INTO certificates VALUES(12,'SC-027','gid://shopify/Order/44','gid://shopify/Customer/101',27,100,'https://cdn.shopify.com/certificate.pdf','https://cdn.shopify.com/preview.png')")
    raw=dict(id=99,name='#SC99',financial_status='paid',customer={'id':101},shipping_address=dict(name='Synthetic Owner',address1='1 Test Street',city='Test',province='NSW',zip='2000',country_code='AU'),line_items=[dict(id=555,variant_id=VARIANT,sku='SC-FCC-A4-OAK',quantity=1,properties=[dict(name='_sports_cave_frame_request',value=REF)])])
    q.execute('INSERT INTO shopify_orders VALUES(%s,%s::jsonb)',(ORDER,json.dumps(raw)))
    return jobs,q,raw

def test_paid_retry_preserves_original_number_and_normal_artwork(paid,monkeypatch):
    jobs,q,raw=paid
    raw['line_items'].append(dict(id=556,sku='NORMAL-ART',quantity=1))
    assert frames.ingest_paid(raw,jobs.connect)==1
    assert frames.ingest_paid(raw,jobs.connect)==1
    q.execute('SELECT count(*) AS n FROM app_settings'); assert q.fetchone()['n']==1
    q.execute('SELECT count(*) AS n FROM edition_orders'); assert q.fetchone()['n']==0
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    current,_=frames.unit(aid,jobs.connect)
    assert current['edition_number']==27 and current['frame_color']=='Oak'
    job=frames.job_for(aid,jobs.connect);assert job['number']==27 and job['total']==100
    jobs.enqueue(job,'synthetic'); assert jobs.read_bound(job['id'],aid)[1]['id']==aid
    from auto_editions_store import Preparations
    assert Preparations(jobs.connect).unit(aid)[0]==current
    monkeypatch.setenv('COLLECTOR_VAULT_ASSET_SIGNING_SECRET','synthetic-test-only')
    normal={'shopify_order_id':ORDER,'shopify_line_item_id':'556','product_title':'Untouched artwork'}
    rows=frames.merge_rows([normal],jobs.connect)
    assert normal in rows and len(rows)==2 and rows[1]['edition_order_id']==aid
    assert 'certificate.pdf' in job['source']['asset']['url']
    import orders_page
    normalized=orders_page._normalise_row(rows[1])
    assert normalized['order']=='#SC99' and normalized['product'].startswith('Framed Collector Certificate')
    assert normalized['edition_order_id']==str(aid)

@pytest.mark.parametrize('change',[lambda r:r.update(cancelled_at='now'),lambda r:r.update(refunds=[{}]),lambda r:r.update(customer={'id':202}),lambda r:r['line_items'][0].update(variant_id='wrong')])
def test_changed_paid_line_blocked(paid,change):
    jobs,q,raw=paid;frames.ingest_paid(raw,jobs.connect)
    change(raw);q.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
    with pytest.raises(ValueError):frames.unit(frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1),jobs.connect)
    assert frames.merge_rows([{'product_title':'Normal row'}],jobs.connect)==[{'product_title':'Normal row'}]

def test_normalized_mirror_and_quantity_units(paid):
    jobs,q,raw=paid;raw['line_items'][0]['quantity']=2
    frames.ingest_paid(raw,jobs.connect)
    raw['shopify_customer_id']='gid://shopify/Customer/101';raw.pop('customer')
    raw['line_items'][0]['shopify_line_item_id']='gid://shopify/LineItem/555';raw['line_items'][0].pop('id')
    q.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
    for ordinal in (1,2):assert frames.unit(frames.allocation_id(ORDER,'gid://shopify/LineItem/555',ordinal),jobs.connect)[0]['unit_ordinal']==ordinal

def test_upscale_keeps_certificate_and_print_encoding(tmp_path):
    stream=io.BytesIO()
    with Image.new('RGB',(700,500),'white') as image:image.save(stream,'PNG')
    path=tmp_path/'print.jpg';result=frames.render(stream.getvalue(),'image/png',path)
    assert result['scale']==4 and result['dimensions']==[2800,2000]
    with Image.open(path) as image:
        assert image.info['dpi']==(300,300) and image.info['icc_profile']
        assert JpegImagePlugin.get_sampling(image)==0
        assert all(v==1 for table in image.quantization.values() for v in table)

def test_single_page_pdf_render(tmp_path):
    import pypdfium2 as pdfium
    doc=pdfium.PdfDocument.new();doc.new_page(72,50)
    stream=io.BytesIO();doc.save(stream);doc.close()
    result=frames.render(stream.getvalue(),'application/pdf',tmp_path/'pdf.jpg')
    assert result['source_dimensions']==[300,209]

def test_uuid_response_is_json_serializable():
    import collector_vault_api as api
    reference=uuid.uuid4()
    response=api._json({'request_reference':reference})
    assert json.loads(response.body)['request_reference']==str(reference)

@pytest.mark.parametrize('color,sku',[('Black','SC-FCC-A4-BLK'),('Oak','SC-FCC-A4-OAK'),('White','SC-FCC-A4-WHT')])
def test_small_colour_and_exact_source_join_normal_preparation(paid,monkeypatch,color,sku):
    import auto_editions_runtime as runtime
    import auto_editions_cloud as cloud
    import prodigi_preparation as prep
    import os_pages
    jobs,q,raw=paid;raw['line_items'][0]['sku']=sku
    frames.ingest_paid(raw,jobs.connect)
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    job=frames.job_for(aid,jobs.connect);jobs.enqueue(job,'synthetic');record=jobs.claim()
    from certificate_frame_print import FORMAT, spec_hash
    result=dict(status='Ready',retained=True,dimensions=[3508,2480],source_dimensions=[3508,2480],source_sha256=spec_hash(job['source']['print_spec']),sha256='a'*64,output={'sha256':'a'*64,'bytes':123},edition_number=27,edition_total=100,
        print_format=FORMAT,print_spec_sha256=spec_hash(job['source']['print_spec']),template_sha256='c'*64)
    jobs.finish(job['id'],record['lease_token'],result=result)
    snapshot=frames.resolve(aid,jobs.connect)
    assert snapshot['mapping']==os_pages.prodigi_mapping_for_frame_size(color,'S')
    assert snapshot['mapping']['prodigi_code']=='GLOBAL-CFP-A4'
    assert snapshot['number']==27 and snapshot['identity']['line_id']=='gid://shopify/LineItem/555'
    monkeypatch.setattr(prep,'connect',jobs.connect)
    assert prep.resolve(aid)==snapshot
    from auto_editions_store import Preparations
    monkeypatch.setattr(runtime,'stores',lambda:(Preparations(jobs.connect),jobs))
    monkeypatch.setattr(runtime,'storage',lambda:'storage')
    assert runtime.job_for(aid)==(job,'storage')
    assert frames.identity_proof(snapshot)
    changed=deepcopy(snapshot);changed['rendered_number']=28
    assert not frames.identity_proof(changed)
    changed=deepcopy(snapshot);changed['certificate_evidence'].pop('print_format')
    assert not frames.identity_proof(changed)


def test_reconciliation_payload_preserves_issued_certificate_and_normalized_identity():
    raw={'financial_status':'PAID','shopify_customer_id':'gid://shopify/Customer/101',
         'line_items':[{'shopify_line_item_id':'555','shopify_variant_id':VARIANT,'sku':'SC-FCC-A4-OAK','quantity':1}]}
    payload=frames.paid_mirror_payload(raw,ORDER,'#SC99')
    assert payload['admin_graphql_api_id']==ORDER
    assert payload['customer']['id']=='gid://shopify/Customer/101'
    assert payload['line_items'][0]['id']=='555'
    assert payload['line_items'][0]['variant_id']==VARIANT
    assert frames.is_certificate_line(payload['line_items'][0])
    assert not frames.is_certificate_line({'sku':'NORMAL-ART'})
    assert raw['line_items'][0].get('id') is None

@pytest.mark.parametrize('fields',[{'financial_status':'pending'},{'cancelled_at':'now'},{'refunds':[{}]},{'refund_pending':True}])
def test_reconciliation_never_admits_unpaid_cancelled_or_refunded_mirrors(fields):
    with pytest.raises(ValueError):frames.paid_mirror_payload(dict(financial_status='paid',**{k:v for k,v in fields.items() if k!='financial_status'}) if 'financial_status' not in fields else fields,ORDER,'#SC99')


@pytest.mark.parametrize('ordered_before_fanout',[False,True])
def test_missed_paid_event_reconciles_once_into_existing_certificate_identity(paid,monkeypatch,ordered_before_fanout):
    import collector_vault as vault
    jobs,q,raw=paid
    q.execute("ALTER TABLE collector_frame_requests ADD COLUMN framed_shopify_order_name text, ADD COLUMN ordered_at timestamptz, ADD COLUMN updated_at timestamptz, ADD COLUMN customer_hash text")
    q.execute("ALTER TABLE collector_frame_requests ALTER COLUMN request_reference TYPE uuid USING request_reference::uuid")
    if not ordered_before_fanout:
        q.execute("UPDATE collector_frame_requests SET status='pending',framed_shopify_order_id=NULL")
    raw['line_items'][0]['product_id']='gid://shopify/Product/10332579103027'
    q.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
    monkeypatch.delenv('FRAMED_CERTIFICATE_VARIANT_ID',raising=False)
    monkeypatch.delenv('FRAMED_CERTIFICATE_PRODUCT_ID',raising=False)
    monkeypatch.setattr(jobs.connect,'commit',lambda self:None,raising=False)
    monkeypatch.setattr(vault.supabase_backend,'connect',jobs.connect)
    monkeypatch.setattr(vault,'_record_hashed_event',lambda *a,**kw:None)
    assert frames.reconcile_paid(jobs.connect)==1
    assert frames.reconcile_paid(jobs.connect)==0
    q.execute('SELECT value FROM app_settings');units=q.fetchall()
    assert len(units)==1
    assert units[0]['value']['edition_number']==27
    q.execute('SELECT count(*) AS n FROM edition_orders');assert q.fetchone()['n']==0


def test_stale_original_webhook_cannot_hide_mirror_refund_or_cancellation():
    original=dict(id=99,financial_status='paid',customer={'id':101})
    for fields in ({'cancelled_at':'now'},{'_orders_refund':{'blocked':True}},{'refunds':[{}]}):
        with pytest.raises(ValueError):
            frames.paid_mirror_payload(dict(financial_status='paid',raw_payload=original,**fields),ORDER,'#SC99')


def test_reconciliation_uses_current_mirror_line_instead_of_stale_webhook():
    mirror={'financial_status':'paid','shopify_customer_id':'gid://shopify/Customer/101',
            'line_items':[{'shopify_line_item_id':'555','shopify_variant_id':VARIANT,'shopify_product_id':'gid://shopify/Product/10332579103027','quantity':1}],
            'raw_payload':{'id':99,'financial_status':'paid','customer':{'id':999},'line_items':[{'id':777,'variant_id':'old'}]}}
    payload=frames.paid_mirror_payload(mirror,ORDER,'#SC99')
    assert payload['customer']['id']=='gid://shopify/Customer/101'
    assert payload['line_items'][0]['id']=='555' and payload['line_items'][0]['variant_id']==VARIANT
    assert payload['line_items'][0]['product_id']=='gid://shopify/Product/10332579103027'


def test_legacy_paid_certificate_renders_current_a4_without_reissuing_identity(paid,tmp_path,monkeypatch):
    import certificate_frame_print as printing
    import auto_editions as ae
    jobs,q,raw=paid;frames.ingest_paid(raw,jobs.connect)
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    job=frames.job_for(aid,jobs.connect)
    original=deepcopy(job['source']['asset'])
    assert original['url']=='https://cdn.shopify.com/certificate.pdf'
    monkeypatch.setattr(frames,'fetch_source',lambda *a:pytest.fail('Legacy PDF must not be stretched into the current format'))
    captured={}
    class Assets:
        def publish_output(self,current,path):
            captured['bytes']=path.read_bytes()
            return dict(path='retained/current.jpg',sha256=ae.file_hash(path))
    result=frames.execute(job,Assets())
    assert result['dimensions']==[3508,2480] and result['scale']==1
    assert result['print_format']==printing.FORMAT and result['edition_number']==27 and result['edition_total']==100
    assert job['source']['asset']==original
    with Image.open(io.BytesIO(captured['bytes'])) as image:
        assert image.size==(3508,2480) and image.info['dpi']==(300,300) and image.info['icc_profile']
        assert JpegImagePlugin.get_sampling(image)==0
        assert all(v==1 for t in image.quantization.values() for v in t)
    # Independent supplier QA sees a native current A4 composition, never the
    # legacy PDF's enlarged low-resolution dimensions.
    ready=deepcopy(result);ready['output']['bytes']=len(captured['bytes'])
    jobs.enqueue(job,'synthetic');claimed=jobs.claim()
    jobs.finish(job['id'],claimed['lease_token'],result=ready)
    snapshot=frames.resolve(aid,jobs.connect)
    import auto_editions_runtime as runtime
    import prodigi_artwork
    monkeypatch.setattr(runtime,'job_for',lambda n:(job,None))
    path=tmp_path/'current.jpg';path.write_bytes(captured['bytes'])
    monkeypatch.setattr(prodigi_artwork,'fetch',lambda *a:path)
    class Provider:
        def catalogue(self,sku):return dict(sku=sku,printAreas=[dict(name='default',widthMm=210,heightMm=297,recommendedDpi=300)])
        def validate_asset(self,*a):return dict(valid=True,status='valid',issues=[])
    approval=frames.approve(snapshot,Provider(),'synthetic-asset')
    assert approval['print_ready'] and approval['blockers']==[] and min(approval['source_ppi'])>299.5
    assert frames.evidence_matches(approval,snapshot)
    q.execute('SELECT certificate_id,edition_number,certificate_pdf_url FROM certificates');saved=q.fetchone()
    assert saved==dict(certificate_id='SC-027',edition_number=27,certificate_pdf_url=original['url'])
    q.execute('SELECT count(*) AS n FROM edition_orders');assert q.fetchone()['n']==0
    updated=deepcopy(job);updated['source']['print_spec']['number']=28
    with pytest.raises(ValueError,match='identity changed'):printing.render(updated,tmp_path/'wrong.jpg')


def test_changed_current_template_invalidates_retained_legacy_print_job(paid,monkeypatch):
    import certificate_frame_print as printing
    jobs,q,raw=paid;frames.ingest_paid(raw,jobs.connect)
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    before=frames.job_for(aid,jobs.connect)
    changed=printing.presentation();changed['format']='next-reviewed-format'
    monkeypatch.setattr(printing,'presentation',lambda:changed)
    after=frames.job_for(aid,jobs.connect)
    assert before['id']!=after['id'] and before['identity']['allocation_id']==after['identity']['allocation_id']
    assert before['number']==after['number']==27


@pytest.mark.parametrize('changes',[{'status':'Submitted'},{'status':'Browser uploading'},
    {'browser':{'started':True}}, {'product_browser':{'started':True}},
    {'submission':{'intent':'present'}},{'document_write_intent':{'reserved':True}},
    {'snapshot':{'source_kind':'artwork'}}])
def test_current_format_upgrade_never_replays_uncertain_or_submitted_work(changes):
    existing=dict(status='Needs review',snapshot={'source_kind':'framed_certificate'},browser={'started':False})
    assert frames.upgradeable(existing)
    assert not frames.upgradeable(dict(existing,**changes))


def test_existing_legacy_frame_prepares_new_job_then_uses_full_guarded_reset(paid,monkeypatch):
    import prodigi_preparation as prep
    import prodigi_reset
    import auto_editions_runtime as runtime
    jobs,q,raw=paid;frames.ingest_paid(raw,jobs.connect)
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    old=dict(status='Needs review',allocation_id=aid,browser={'started':False},
             snapshot={'source_kind':'framed_certificate','job_id':'legacy-job'})
    monkeypatch.setattr(prep,'read',lambda n:old)
    monkeypatch.setattr(runtime,'start_worker',lambda:None)
    resets=[];monkeypatch.setattr(prodigi_reset,'reset_order',lambda actor,n:resets.append(n))
    assert frames.admit({'id':'synthetic'},jobs.connect)==1
    assert resets==[]
    job=frames.job_for(aid,jobs.connect);claimed=jobs.claim()
    jobs.finish(job['id'],claimed['lease_token'],result={'status':'Ready'})
    assert frames.admit({'id':'synthetic'},jobs.connect)==1 and resets==[aid]
    old['snapshot']['job_id']=job['id']
    assert frames.admit({'id':'synthetic'},jobs.connect)==0 and resets==[aid]


def test_supplier_completion_reuses_original_certificate_and_never_allocates_another(paid,monkeypatch):
    import prodigi_submission as submit
    import prodigi_preparation as prep
    import certificate_job
    jobs,q,raw=paid;frames.ingest_paid(raw,jobs.connect)
    aid=frames.allocation_id(ORDER,'gid://shopify/LineItem/555',1)
    job=frames.job_for(aid,jobs.connect)
    value=dict(allocation_id=aid,snapshot=dict(source_kind='framed_certificate',identity=job['identity'],number=27,total=100))
    monkeypatch.setattr(prep,'connect',jobs.connect)
    monkeypatch.setattr(certificate_job,'run_certificate_job_with_timeout',lambda *a,**kw:pytest.fail('A framed copy must not issue another certificate'))
    assert submit.complete_certificate(value)=='https://cdn.shopify.com/certificate.pdf'
    q.execute('SELECT count(*) AS n FROM certificates');assert q.fetchone()['n']==1
    q.execute('SELECT count(*) AS n FROM edition_orders');assert q.fetchone()['n']==0
    value['snapshot']['number']=1
    with pytest.raises(ValueError,match='original issued certificate'):submit.complete_certificate(value)
