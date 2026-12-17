"""Offline coverage of the paired pause, exact-file gate and one-shot release."""
from copy import deepcopy
import pytest
import requests
from test_auto_editions_jobs import database
from test_prodigi_preparation import store,offline
from test_prodigi_group_originals import drafts,seed
import prodigi_numbered_hold as hold
import prodigi_release_guard as guard
import prodigi_submission as submit
import prodigi_preparation as prep
import prodigi_dashboard_qa as qa
import prodigi_status_sync as sync


def setup_guard(count,monkeypatch,state='on_hold'):
    rows,p,auth,_,originals=drafts(count,monkeypatch)
    monkeypatch.setattr(qa,'identity_proof',lambda s:True)
    auth.update(numbered_guard_since='2026-01-01T00:00:00+00:00')
    p.data.update(merchantReference='123',status=state,allowedActions=['update','submit' if state=='draft' else 'resume'])
    p.find=lambda ref:[deepcopy(p.data)]
    pinned=qa.pinned_order(p.data)
    pinned['shippingMethod']=p.data.get('shippingMethod')
    for row in rows:
        row['dashboard_qa'].update(before=deepcopy(p.data),validated_order_hash=prep.digest(pinned))
    with prep.connect() as c,c.cursor() as q:
        q.execute('''CREATE TABLE shopify_orders(shopify_order_id text, created_at timestamptz,
            cancelled_at timestamptz, financial_status text, fulfillment_status text)''')
        q.execute("INSERT INTO shopify_orders VALUES('123','2026-01-02',null,'paid',null)")
        q.execute('''CREATE TABLE edition_orders(id int,shopify_order_id text, shopify_line_item_id text,
            edition_number int,status text, allocation_valid boolean,identity_enforced boolean,invalidated_at timestamptz)''')
        for row in rows:
            q.execute("INSERT INTO edition_orders VALUES(%s,'123',%s,%s,'assigned',true,true,null)",
                      (row['allocation_id'],row['snapshot']['identity']['line_id'],row['snapshot']['number']))
    return rows,p,auth,originals


def secure(p,auth):
    import orders_handoff_delivery as delivery
    hold.scan(auth,p)
    plan=hold.claim()
    assert plan and hold.wire(plan['key']) and not hold.claim()
    with prep.connect() as c,c.cursor() as q:
        assert delivery.usable(q,plan)
    args=(plan['key'],plan['token'],plan['sha256'])
    assert hold.permit(*args)['permitted']
    with pytest.raises(ValueError):hold.permit(*args)
    assert hold.finish(*args[:2],'merge-hold-confirmed')['status']=='secured'
    assert not hold.claim()


@pytest.mark.parametrize('count,state',[(1,'on_hold'),(2,'paused'),(2,'draft')])
def test_future_paid_exact_group_once(store,monkeypatch,count,state):
    rows,p,auth,_=setup_guard(count,monkeypatch,state)
    seed(rows,auth)
    calls=[]
    def release(oid,receipt,current):
        assert receipt['attempted_at'] and receipt['phase']=='posting' and auth==current
        calls.append(oid)
        p.data['status']='in_production'
    p.release_numbered=release
    if state!='draft':secure(p,auth)
    submit.tick()
    submit.tick()
    v=prep.read(1)
    assert calls+p.submits==['99'],v['message']
    assert calls==([] if state=='draft' else ['99'])
    for row in rows:
        v=prep.read(row['allocation_id'])
        assert v['submission']['attempted_at'] and not v.get('certificate_url')
        current=deepcopy(p.data)
        current['status']='in_production'
        for i in current['items']:i['assets'][0]['status']='Success'
        sync.refresh(v,current,lambda _:None)
        assert v['status']=='Certificate pending'


@pytest.mark.parametrize('fault',['unsecured','bytes','edition','cancel','changed','offline','duplicate','hold','timeout'])
def test_wrong_or_uncertain_never_released_twice(store,monkeypatch,fault):
    rows,p,auth,originals=setup_guard(2,monkeypatch)
    if fault=='bytes':originals[list(originals)[1]]=b'x'*100
    if fault=='edition':rows[1]['snapshot']['rendered_number']=77
    if fault=='duplicate':
        rows[1]['snapshot']['output']['sha256']=rows[0]['snapshot']['output']['sha256']
        rows[1]['browser']['original_sha256']=rows[0]['browser']['original_sha256']
        rows[1]['fingerprint']=prep.digest(rows[1]['snapshot'])
        originals[list(originals)[1]]=originals[list(originals)[0]]
    seed(rows,auth)
    if fault!='unsecured':secure(p,auth)
    if fault=='cancel':
        with store() as c,c.cursor() as q:q.execute('UPDATE shopify_orders SET cancelled_at=now()')
    if fault=='hold':p.data['statusHistory']=[{'status':'paused'}]
    if fault=='offline':monkeypatch.setattr(requests,'get',lambda *a,**kw: (_ for _ in ()).throw(requests.Timeout()))
    if fault=='changed':
        original=p.order
        reads=[]
        def change(key):
            order=original(key)
            if reads:order['items'][1]['assets'][0]['url']='https://fixture/replaced'
            reads.append(key)
            return order
        p.order=change
    calls=[]
    def timeout(*args):
        calls.append(1)
        raise requests.Timeout()
    p.release_numbered=timeout
    submit.tick()
    submit.tick()
    assert calls==([1] if fault=='timeout' else []) and not p.submits
    assert all(not prep.read(i).get('certificate_url') for i in [1,2])


def test_draft_post_changed_during_timer_reholds_without_another_post(store,monkeypatch):
    rows,p,auth,_=setup_guard(2,monkeypatch,'draft')
    seed(rows,auth)
    submit.tick()
    assert p.submits==['99']
    p.data.update(allowedActions=['update','resume'])
    p.data['items'][1]['assets'][0]['url']='https://fixture/old'
    v=prep.read(1)
    sync.refresh(v,p.data,lambda _:None)
    assert 'emergency pause' in v['message']
    plan=hold.claim()
    assert plan and plan['order_id']=='99'
    assert hold.permit(plan['key'],plan['token'],plan['sha256'])['permitted']
    hold.finish(plan['key'],plan['token'],'merge-hold-confirmed')
    assert not hold.claim() and p.submits==['99']


@pytest.mark.parametrize('kind',['prior','flag','approval','disabled','missing','unpaid'])
def test_unrelated_and_unsafe_do_not_resume(store,monkeypatch,kind):
    rows,p,auth,_=setup_guard(1,monkeypatch)
    if kind=='disabled':auth.pop('numbered_guard_since')
    seed(rows,auth)
    p.release_numbered=lambda *_:pytest.fail('unexpected release')
    with store() as c,c.cursor() as q:
        if kind=='prior':q.execute("UPDATE shopify_orders SET created_at='2025-01-01'")
        if kind=='flag':hold.save(q,'inbox_companion_order:123',dict(blocking=True))
        if kind=='unpaid':q.execute("UPDATE shopify_orders SET financial_status='refunded'")
    if kind in ('flag','approval','unpaid','missing'):secure(p,auth)
    if kind=='approval':monkeypatch.setattr(qa,'identity_proof',lambda s:False)
    if kind=='missing':p.data['allowedActions']=['update']
    submit.tick()
    assert not p.submits and not (prep.read(1).get('submission') or {}).get('attempted_at')


def test_protect_before_jpg_and_retry_hold_only(store,monkeypatch):
    rows,p,auth,_=setup_guard(1,monkeypatch)
    seed([],auth)
    hold.scan(auth,p)
    plan=hold.claim()
    assert plan and not prep.read(1)
    assert hold.permit(plan['key'],plan['token'],plan['sha256'])['permitted']
    assert hold.finish(plan['key'],plan['token'],'merge-hold','timeout')['status']=='ready'
    assert not hold.claim() and not p.submits
    with store() as c,c.cursor() as q:
        raw=hold.PREFIX+prep.digest('99')[:24]
        job=hold.read(q,raw)
        job['due']=hold.stamp(-1)
        hold.save(q,raw,job)
    newer=hold.claim()
    assert newer['token']!=plan['token']
    with pytest.raises(ValueError):hold.finish(plan['key'],plan['token'],'merge-hold-confirmed')


def test_resume_http_boundary(monkeypatch):
    from prodigi_client import Client,ProdigiError
    from prodigi_submission_recovery import POLICY
    from types import SimpleNamespace
    auth=dict(enabled=True,numbered_guard_since=prep.now())
    monkeypatch.setattr(submit,'setting',lambda:auth)
    calls=[]
    def request(method,url,**kw):
        calls.append((method,url,kw['allow_redirects']))
        return SimpleNamespace(status_code=200)
    client=Client(key='fake',transport=SimpleNamespace(request=request))
    receipt=dict(numbered_action='resume',release_order='99',adopted_paused=True,policy=POLICY,
                 phase='posting',attempted_at=prep.now())
    for change in [dict(attempted_at=None),dict(phase='preflight'),dict(release_order='100')]:
        with pytest.raises(ProdigiError):client.release_numbered('99',{**receipt,**change},auth)
    client.release_numbered('99',receipt,auth)
    assert calls==[('POST','https://api.prodigi.com/v5/orders/99:resume',False)]


@pytest.mark.parametrize('colour',['red','grey','blue'])
def test_transformed_supplier_pixels_must_match_exact_original(monkeypatch,colour):
    import io,hashlib
    from PIL import Image
    from types import SimpleNamespace
    from test_prodigi_print_transport import Response,SOURCE
    from prodigi_browser import verify_original
    def image(c,fmt):
        out=io.BytesIO()
        Image.new('RGB',(150,100),c).save(out,format=fmt)
        return out.getvalue()
    jpg=image('red','JPEG')
    source='https://live-services.pwinty.com/image-library/asset/original'
    asset=dict(name='numbered',id='exact',url=source,status='ready',mimeType='image/jpeg',
               sizeBytes=len(jpg),dimensions={'widthPx':150,'heightPx':100})
    provider=SimpleNamespace(asset=lambda _:asset,asset_transformations=lambda _:[
        dict(id='synthetic',assetId='exact',url=SOURCE,status='ready')])
    monkeypatch.setattr(requests,'get',lambda url,**kw:Response(jpg if url==source else image(colour,'PNG')))
    output=dict(bytes=len(jpg),sha256=hashlib.sha256(jpg).hexdigest())
    def check():return verify_original(provider,SOURCE,'numbered',output,[150,100],asset_id='exact',compare_pixels=True)
    if colour=='red':assert check()==('exact',True)
    else:
        with pytest.raises(ValueError,match='visually'):check()


def test_unconfirmed_pause_alert_clears_after_verified_hold(database):
    from test_orders_auto_jpg import tables
    from orders_companion_header import snapshot
    import json
    jobs,sql=database
    tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    key=hold.PREFIX+'a'*24
    job=dict(phase='ready',discovered_at=hold.stamp(-360),order_id='99',label='#SYNTHETIC')
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(job)))
    result=snapshot(jobs.connect)
    assert result['jobs'][0]['label']=='Prodigi pause unconfirmed'
    job['phase']='secured'
    sql.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(job),key))
    assert not snapshot(jobs.connect)['jobs']


def test_unrelated_supplier_line_and_draft_are_left_alone(store,monkeypatch):
    rows,p,auth,_=setup_guard(1,monkeypatch)
    seed([],auth)
    p.data['items'][0]['merchantReference']='different'
    hold.scan(auth,p)
    assert not hold.claim()
    assert not p.submits


def test_same_shopify_line_with_two_distinct_numbered_units(store,monkeypatch):
    rows,p,auth,_=setup_guard(2,monkeypatch,'draft')
    rows[1]['snapshot']['identity'].update(line_id='456',ordinal=2)
    rows[1]['fingerprint']=prep.digest(rows[1]['snapshot'])
    with store() as c,c.cursor() as q:
        q.execute("UPDATE edition_orders SET shopify_line_item_id='456' WHERE id=2")
        guard.allocations(q,rows,auth)
        with pytest.raises(ValueError,match='complete numbered'):guard.allocations(q,rows[:1],auth)


def test_new_hold_ready_even_if_worker_clock_ahead_but_retry_still_waits(store,monkeypatch):
    rows,p,auth,_=setup_guard(1,monkeypatch)
    seed([],auth)
    hold.scan(auth,p)
    key=hold.PREFIX+prep.digest('99')[:24]
    with store() as c,c.cursor() as q:
        saved=hold.read(q,key)
        saved['due']=hold.stamp(5)
        hold.save(q,key,saved)
    plan=hold.claim()
    assert plan and not hold.claim()
    with store() as c,c.cursor() as q:
        saved=hold.read(q,key)
        saved.update(phase='ready',due=hold.stamp(60))
        hold.save(q,key,saved)
    assert not hold.claim()
