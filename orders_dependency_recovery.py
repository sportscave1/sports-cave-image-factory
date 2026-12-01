"""Resume only unchanged source checks or newly available artwork dependencies.

No reset, new edition allocation, Save replay, approval or supplier writes.
"""
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_stage as stages
import logging

LOG=logging.getLogger(__name__)

SOURCE_MESSAGE='Allocation, artwork or Fulfilment mapping changed. Manual reconciliation is required.'


def unchanged_source_candidate(value,fresh):
    failure=value.get('last_failure') or {}
    return (value.get('status')=='Needs review' and failure.get('stage')=='supplier_match'
        and failure.get('message')==SOURCE_MESSAGE
        and not any(value.get(k) for k in ('browser','product_browser','write_intent',
            'document_write_intent','submission','hidden','reset_authorisation'))
        and prep.source_matches(value,fresh))


@stages.stale_result(False)
def resume_source(key):
    provider,resolver,_,sandbox=browser.context(key)
    if sandbox:return False
    with stages.edit(browser.LOCK) as cur:
        value=browser.read(cur,key)
        value['dependency_checked_at']=prep.now()
        browser.save(cur,key,value)
        try:
            fresh=resolver(value['allocation_id'])
        except Exception as error:
            LOG.warning('Source recovery deferred allocation=%s kind=%s',value['allocation_id'],type(error).__name__)
            return False
        if not unchanged_source_candidate(value,fresh):return False
        if value.get('order_id'):
            order=provider.order(value['order_id'])
            item=prep.validate_order(order,fresh,value['order_id'],value['item_id'],allow_unselected=True)
            if browser.has_existing_artwork(item):return False
        value.setdefault('history',[]).append(dict(at=prep.now(),event='unchanged_source_recovered',previous_failure=value['last_failure']))
        value.pop('last_failure',None)
        value.update(status='Queued',message='The complete source is unchanged again; continuing this existing allocation with fresh supplier verification.')
        browser.save(cur,key,value)
        return True


@stages.stale_result(False)
def resume_unused_signin(key):
    provider,resolver,_,sandbox=browser.context(key)
    if sandbox:return False
    with stages.edit(browser.LOCK) as q:
        value=browser.read(q,key);receipt=value.get('browser') or {};wait=value.get('signin_wait') or {}
        if (value.get('status')!='Needs review' or receipt.get('started') is not False
                or receipt.get('verified') or wait.get('state')!='review' or wait.get('kind')!='artwork'
                or wait.get('claim')!=receipt.get('token_hash') or not receipt.get('token_hash')
                or any(value.get(k) for k in ('product_browser','submission','write_intent','document_write_intent','hidden','reset_authorisation'))):return False
        snap,order,item=browser.checked(value,provider,resolver,False)
        if (browser.has_existing_artwork(item) or (item.get('assets') or [])!=receipt.get('empty_slots',[])
                or browser.business(order,item['id'])!=receipt['before']):return False
        value.setdefault('signin_history',[]).append(dict(at=prep.now(),kind='artwork',event='restored_source_unused_handoff_retired',previous_message=value.get('message')))
        value.pop('browser');value.pop('signin_wait');value.pop('last_failure',None)
        value.update(status=browser.WAITING,message='The original source and empty supplier item match again. Continuing with a fresh upload handoff.')
        browser.save(q,key,value)
        return True


def recover(actor,limit=2):
    prep.require_user(actor)
    with prep.connect() as c,c.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status'='Needs review' AND value->'last_failure'->>'stage'='supplier_match'
          AND value->'last_failure'->>'message'=%s ORDER BY COALESCE(value->>'dependency_checked_at',''),updated_at LIMIT %s""",(SOURCE_MESSAGE,limit))
        keys=[r['key'] for r in q.fetchall()]
        q.execute("""SELECT e.id FROM edition_orders e
          JOIN auto_edition_onboarding a ON a.product_gid=e.shopify_product_gid AND a.status='Cloud Ready'
          JOIN app_settings f ON f.key='prodigi_prepare_failure:'||e.id::text AND f.value->>'active'='true'
          LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||e.id::text
          WHERE p.key IS NULL AND e.status='assigned' AND e.allocation_valid=true
          AND e.identity_enforced=true AND e.invalidated_at IS NULL
          AND f.updated_at<a.updated_at ORDER BY f.updated_at LIMIT %s""",(limit,))
        ids=[r['id'] for r in q.fetchall()]
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status'='Needs review' AND value->'signin_wait'->>'state'='review'
          AND value->'signin_wait'->>'kind'='artwork' AND value->'browser'->>'started'='false'
          ORDER BY updated_at LIMIT %s""",(limit,))
        unused_signins=[r['key'] for r in q.fetchall()]
    for key in keys:
        try:resume_source(key)
        except Exception as error:
            LOG.warning('Source recovery deferred key=%s kind=%s',key,type(error).__name__)
    for key in unused_signins:
        try:resume_unused_signin(key)
        except Exception as error:
            LOG.warning('Unused sign-in recovery deferred key=%s kind=%s',key,type(error).__name__)
    for aid in ids:
        try:prep.request(actor,aid)
        except (ValueError,PermissionError):pass
