"""Full Reset through the disposable SQL journal after a PSD revision change."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import pytest
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_product_browser as product
import prodigi_reset as reset
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_reset import draft


def test_reset_commits_fresh_artwork_only_after_retiring_expired_selection(draft):
    provider,fresh=draft
    with prep.connect() as conn,conn.cursor() as cur:
        old=prep.read(1)
        before=deepcopy(provider.data);before['items'][0].update(sku=None,attributes={},assets=[])
        provider.data['items'][0]['assets']=[]
        old['snapshot']['identity'].update(allocation_id=1,variant_id='synthetic-variant',number=old['snapshot']['number'],
            total=old['snapshot']['total'],source={'product_gid':'synthetic-product','file_id':'id:synthetic','revision':'old','content_hash':'a'*64},
            preparation='b'*64)
        old['fingerprint']=prep.digest(old['snapshot'])
        fresh.clear();fresh.update(deepcopy(old['snapshot']))
        fresh['identity']['source'].update(revision='new',content_hash='c'*64)
        fresh['identity']['preparation']='d'*64
        fresh['job_id']='e'*64;fresh['output']['sha256']='f'*64
        old['product_browser']=dict(started=True,token_hash=prep.digest('retired-product-token'),
            permitted_at=(datetime.now(timezone.utc)-timedelta(minutes=20)).isoformat(),
            claimed_at=(datetime.now(timezone.utc)-timedelta(minutes=21)).isoformat(),
            before=product.business(before,'88'),blank_item=deepcopy(before['items'][0]))
        for field in ('browser','write_intent','dashboard_qa'):old.pop(field,None)
        prep.save(cur,old)
    result=reset.reset_order({'id':'owner'},1)
    assert result['snapshot']==fresh and result['status']=='Queued'
    assert result['allocation_id']==1 and result['order_id']=='99' and result['item_id']=='88'
    assert result['reset_authorisation']['assets']==[] and not result.get('product_browser')
    assert not provider.writes and not browser.has_existing_artwork(provider.data['items'][0])
    with prep.connect() as conn,conn.cursor() as cur:
        cur.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_reset_history:1:%%'")
        history=cur.fetchall()
    assert len(history)==1 and history[0]['value']['snapshot']==old['snapshot']
    retired=history[0]['value']['product_browser_history'][-1]
    assert retired['retired_for_reset']['replacement_fingerprint']==prep.digest(fresh)
    assert not retired.get('verified')
    with pytest.raises(PermissionError):product.permit('product:prodigi_prepare:1','retired-product-token',prep.digest(fresh))
