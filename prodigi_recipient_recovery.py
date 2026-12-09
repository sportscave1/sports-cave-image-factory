"""Repair the old apartment/company projection using fresh independent reads.

This changes no supplier address and grants no write or submission permission.
Saved artwork remains pinned; item QA runs again with the complete address.
"""
from copy import deepcopy
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_stage as stages


def legacy_recipient(fresh):
    recipient=deepcopy(fresh.get('recipient') or {})
    parts=recipient.pop('shopify_line2',None)
    if not isinstance(parts,dict) or set(parts)!={'address2','company'} or not all(parts.values()):return None
    if recipient.get('address',{}).get('line2')!=parts['address2']+', '+parts['company']:return None
    recipient['address']['line2']=parts['address2']
    return recipient


def recover(user):
    prep.require_user(user)
    from companion_poll_transaction import connection
    with connection(prep.connect) as conn,conn.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status' IN ('Needs QA','Needs review','Waiting for order','Awaiting browser upload')
          AND NOT value->'snapshot'->'recipient' ? 'shopify_line2'
          AND NOT COALESCE((value->>'hidden')::boolean,false)
          AND NOT value ? 'submission' AND NOT value ? 'consolidation_binding'
          AND (value->'snapshot'->'recipient'->'address'->>'line2') IS NOT NULL
          AND COALESCE((value->>'recipient_recovery_retry_at')::timestamptz,'epoch')<=now()
          ORDER BY updated_at LIMIT 2""")
        keys=[r['key'] for r in q.fetchall()]
    recovered=0
    for key in keys:
        try:recovered+=bool(recover_one(key))
        except (ValueError,PermissionError):pass
    return recovered


@stages.stale_result(False)
def recover_one(key):
    provider,resolver,_,sandbox=browser.context(key)
    if sandbox:return False
    with stages.edit(browser.LOCK) as q:
        value=browser.read(q,key);before=value.get('snapshot') or {};receipt=value.get('browser') or {}
        # A verified Save keeps its permanent boolean write fence. Preserve it;
        # it must not prevent this read-only correction of address evidence.
        saved_fence=value.get('write_intent') is True and receipt.get('verified') is True
        from orders_execution import read,alive
        if (value.get('status') not in ('Needs QA','Needs review','Waiting for order','Awaiting browser upload')
                or any(value.get(k) for k in ('submission','consolidation_binding','document_write_intent','hidden'))
                or value.get('write_intent') and not saved_fence
                or (value.get('signin_wait') or {}).get('state')=='waiting'
                or prep.digest(before)!=value.get('fingerprint')
                or any(alive(value,read(q,value,kind),kind) for kind in ('artwork','product','qa'))):return False
        # Rotate nonmatching candidates so an ordinary apartment cannot starve
        # the bounded scan. This marker carries no recovery authority.
        from datetime import datetime,timezone,timedelta
        value['recipient_recovery_retry_at']=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
        def defer():
            browser.save(q,key,value)
            return False
        fresh=resolver(value['allocation_id']);legacy=legacy_recipient(fresh)
        old_recipient=before.get('recipient')
        candidate=deepcopy(fresh);candidate['recipient']=legacy
        if not legacy or old_recipient!=legacy or not prep.same_source(before,candidate):
            return defer()
        order=provider.order(value['order_id'])
        from prodigi_qa import address_matches
        if not address_matches(fresh['recipient'],order.get('recipient')):return defer()
        item=prep.validate_order(order,fresh,value['order_id'],value['item_id'])
        if order.get('charges'):return defer()
        if receipt.get('verified') is True:
            if (receipt.get('full_image_fit_verified') is not True or len(item.get('assets') or [])!=1
                    or prep.digest(item['assets'][0].get('url'))!=value.get('url_hash')):return defer()
        elif (receipt.get('started') is not False or browser.has_existing_artwork(item)
                or (item.get('assets') or [])!=receipt.get('empty_slots',[])):return defer()
        value.setdefault('history',[]).append(dict(at=prep.now(),event='shopify_company_line2_recovered',
            previous_snapshot_hash=prep.digest(before),snapshot_hash=prep.digest(fresh)))
        value.update(snapshot=fresh,fingerprint=prep.digest(fresh))
        if value.get('status')=='Needs QA' and receipt.get('verified') is True:
            qa=value.get('dashboard_qa') or {}
            if qa.get('item_only') is True and qa.get('started') is False:
                value.setdefault('dashboard_qa_history',[]).append({k:qa.get(k) for k in ('claimed_at','checked_at','verified','item_only')})
                value.pop('dashboard_qa',None);value.pop('last_failure',None)
                value.update(status='Awaiting dashboard QA',message='Rechecking item QA with the verified Shopify apartment and company. Saved artwork retained.')
        browser.save(q,key,value)
        return True
