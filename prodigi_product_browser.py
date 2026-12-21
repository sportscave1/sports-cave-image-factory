"""One browser selection for an exactly identified, blank imported product.

No supplier API writes. A durable permit precedes Select; independent readback
must prove the canonical SKU/frame and unchanged business before artwork runs.
"""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hmac
import secrets
import time

import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_stage as stages
from prodigi_client import ReadUnavailable, transient_read_status

READ_DELAYS = (30, 120, 300)
WAITING = 'Awaiting product selection'
ACTIVE = 'Selecting product'
READBACK_POLICY='supplier-empty-slot-readback-v2'
DELIVERY_RETRY_POLICY='acknowledged-product-delivery-v1'
WINDOW_ERRORS=('No current window','Prodigi worker window unavailable.')
WINDOW_DELAYS=(90,180,300,600,900,1800)


def missing_window(receipt):
    return (receipt.get('lease_required') is True and receipt.get('started') is False
            and not receipt.get('permitted_at') and receipt.get('client_stage')=='open'
            and receipt.get('client_error') in WINDOW_ERRORS)


def stop_window_recovery(cur,key,value,message,reason):
    value.update(status='Needs review',message=message)
    prep.record_failure(value,'execution.window',message,reason)
    browser.save(cur,key,value)


def window_limit(cur,key,value):
    if value.get('product_window_recoveries',0)<len(WINDOW_DELAYS):return False
    stop_window_recovery(cur,key,value,
        'Companion cannot open a Prodigi window. Open Edge and review this untouched draft.','RetryExhausted')
    return True


def business(order, target):
    result = browser.business(order, target)
    for item in result['items']:
        if str(item['id']) == str(target):
            for key in ('sku', 'catalogueVariantId', 'catalogueProductId', 'attributes',
                        'assets', 'sizing', 'unitPrice', 'lineTotal', 'name', 'productName'):
                item.pop(key, None)
    return result


def after_selection_business(value):
    """Selection can recalculate existing draft line prices, not their currency."""
    result=deepcopy(value)
    for item in result.get('items',[]):
        for key in ('unitPrice','lineTotal'):
            if isinstance(item.get(key),dict):item[key].pop('amount',None)
    return result


def changed_fields(before,after,path=''):
    """Bounded structural paths only; never persist customer/provider values."""
    if before==after:return []
    if isinstance(before,dict) and isinstance(after,dict):
        result=[]
        for k in sorted(before.keys()|after.keys()):
            field=path+'.'+k if path else k
            result.extend([field] if k not in before or k not in after else changed_fields(before[k],after[k],field))
            if len(result)>=40:break
        return result[:40]
    if isinstance(before,list) and isinstance(after,list) and len(before)==len(after):
        return [p for i,(a,b) in enumerate(zip(before,after))
                for p in changed_fields(a,b,f'{path}[{i}]')][:40]
    return [path]


def checked(value, provider, resolver):
    snap = browser.snapshot(value, resolver, False)
    order = provider.order(value['order_id'])
    item = prep.validate_order(order, snap, value['order_id'], value['item_id'], allow_unselected=True,binding=value.get('consolidation_binding'))
    if order.get('charges') or browser.has_existing_artwork(item):
        raise ValueError('Product selection requires an unpaid draft with no existing artwork.')
    return snap, order, item


@stages.stale_result(None)
def claim(*,preferred_order='',lease_supported=False):
    with stages.edit(browser.LOCK) as cur:
        # Use a fixed cutoff so the optimistic stage can repeat the same query.
        now = datetime.now(timezone.utc).timestamp()
        cur.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status'=%s
            AND COALESCE(value#>'{selection_read_retry,due}','0'::jsonb)<=to_jsonb(%s::double precision)
            ORDER BY CASE WHEN value->>'order_id'=%s THEN 0 ELSE 1 END,updated_at LIMIT 20""",
            (WAITING,now,preferred_order))
        for row in cur.fetchall():
            key, value = row['key'], row['value']
            from prodigi_units import pending_root,awaiting_units
            if pending_root(cur,value) or awaiting_units(cur,value):continue
            if value.get('hidden') or not value.get('browser_requested') or any(value.get(k) for k in ('browser','write_intent','submission','product_browser')): continue
            try:
                provider, resolver, _, sandbox = browser.context(key)
                if sandbox: continue
                retry = value.pop('selection_read_retry', {})
                try:
                    snap, order, item = checked(value, provider, resolver)
                except ReadUnavailable as error:
                    # No permit exists yet. Recheck the full draft on a later poll.
                    status = transient_read_status(str(error))
                    count = retry.get('attempts', 0)
                    if (not status or count >= len(READ_DELAYS) or any(k in value for k in
                            ('product_browser', 'browser', 'write_intent', 'submission', 'document_write_intent'))):
                        raise
                    delay = READ_DELAYS[count]
                    value.update(selection_read_retry=dict(attempts=count + 1, due=datetime.now(timezone.utc).timestamp() + delay),
                                 message=f'Prodigi HTTP {status} before product selection. '
                                         f'Read retry {count + 1} of {len(READ_DELAYS)} in {delay}s.')
                    browser.save(cur, key, value)
                    continue
                require_confirmed_blank(value,snap,order,item)
                if item.get('sku') not in (None, ''):
                    value.update(status='Queued', message='Product already selected; verifying artwork preparation.')
                    browser.save(cur, key, value)
                    continue
                # Stage records these reads and repeats them under browser.LOCK
                # before committing a claim. API admission takes that same lock.
                # An original settling between retries still owns this lane.
                cur.execute("""SELECT key,value FROM app_settings WHERE
                  (key=%s AND (value->>'until')::timestamptz>now()) OR
                  (key LIKE 'prodigi_prepare:%%' AND key<>%s AND value->>'order_id'=%s
                   AND value->'api_artwork'->>'policy'='existing-draft-original-v1'
                   AND value->'api_artwork'->>'phase' IN ('prepared','ingest_intent','patch_intent','browser_fallback')
                   AND NOT COALESCE((value->>'hidden')::boolean,false))""",
                    ('orders_api_artwork_lease:'+str(value['order_id']),key,str(value['order_id'])))
                if cur.fetchall():continue
                cur.execute("""SELECT 1 FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
                    AND key<>%s AND value->>'order_id'=%s
                    AND ((value ? 'product_browser' AND NOT COALESCE((value->'product_browser'->>'verified')::boolean,false))
                      OR (value->>'status'='Checking dashboard QA' AND NOT COALESCE((value->'dashboard_qa'->>'verified')::boolean,false)))
                    LIMIT 1""", (key,value['order_id']))
                if cur.fetchone(): continue # Serialize selection within a multi-item order.
                mapping = snap['mapping']
                import os_pages
                size = mapping.get('size') or {'A1':'XL','A2':'L','A3':'M','A4':'S'}.get(mapping['prodigi_code'].rsplit('-',1)[-1], '')
                canonical = os_pages.prodigi_mapping_for_frame_size(mapping['frame'], size)
                if (canonical['prodigi_code'] != mapping['prodigi_code'] or canonical['prodigi_frame_colour'] != mapping['prodigi_frame_colour']):
                    raise ValueError('Product selection differs from the original Fulfilment reference.')
                token = secrets.token_urlsafe(32)
                value['product_browser'] = dict(token_hash=prep.digest(token), started=False,
                    before=business(order,item['id']), blank_item=deepcopy(item), claimed_at=prep.now())
                if lease_supported:value['product_browser']['lease_required']=True
                value.update(status=ACTIVE, message='Selecting the original Fulfilment product and frame.')
                browser.save(cur,key,value)
                return dict(kind='product',key='product:'+key,token=token,environment='live',
                    **({'lease_required':True} if lease_supported else {}),
                    order_id=value['order_id'],item_id=value['item_id'],reference=order['merchantReference'],
                    sku=mapping['prodigi_code'],colour='' if mapping['frame']=='Unframed' else mapping['prodigi_frame_colour'],
                    order_url=f'https://dashboard.prodigi.com/orders/{value["order_id"]}/detail',sha256=prep.digest(snap))
            except ValueError as error:
                value.update(status='Needs review',message=str(error))
                prep.record_failure(value,'product_selection',str(error),type(error).__name__)
                browser.save(cur,key,value)
    return None


def authorised(cur,key,token):
    if not key.startswith('product:prodigi_prepare:'): raise ValueError('Unknown product handoff.')
    key=key.removeprefix('product:')
    value=browser.read(cur,key)
    if not hmac.compare_digest((value.get('product_browser') or {}).get('token_hash',''),prep.digest(token)):
        raise PermissionError('Product handoff token rejected.')
    return key,value


def permit(key,token,sha256):
    with stages.edit(browser.LOCK) as cur:
        raw,value=authorised(cur,key,token)
        from prodigi_units import require_available
        require_available(cur,value)
        from orders_execution import require as require_execution
        require_execution(cur,key,'product',token,value)
        receipt=value['product_browser']
        if receipt['started'] or missing_window(receipt) or value['status']!=ACTIVE or value.get('submission') or (value.get('signin_wait') or {}).get('state')=='waiting':
            raise ValueError('Product selection permit already used or stopped.')
        if (datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds()>900:
            raise ValueError('Product selection handoff expired.')
        provider,resolver,_,_=browser.context(raw)
        snap,order,item=checked(value,provider,resolver)
        require_confirmed_blank(value,snap,order,item)
        if sha256!=prep.digest(snap) or item!=receipt['blank_item'] or business(order,item['id'])!=receipt['before']:
            raise ValueError('Order or mapping changed before product selection.')
        receipt.update(started=True,permitted_at=prep.now())
        browser.save(cur,raw,value)
    return {'permitted':True}


@stages.stale_result({'status':'Handoff unavailable'})
def finish(key,token,stage='product',*,error=''):
    with stages.edit(browser.LOCK) as cur:
        try: raw,value=authorised(cur,key,token)
        except (ValueError,PermissionError): return {'status':'Handoff unavailable'}
        return complete(cur,raw,value,stage,error=error)


def blank_digest(snap,order,item):
    return prep.digest(dict(source=snap,order=business(order,item['id']),item=item,status=order.get('status')))


def require_confirmed_blank(value,snap,order,item):
    if value.get('product_window_digest'):
        from inbox_companion import submission_guard
        submission_guard(value)
        if blank_digest(snap,order,item)!=value['product_window_digest']:
            raise ValueError('The draft changed after Edge window recovery. Review the original item.')
    if value.get('product_reselection'):
        from inbox_companion import submission_guard
        submission_guard(value)
        if blank_digest(snap,order,item)!=value['product_reselection']['digest']:
            raise ValueError('The confirmed empty draft changed before selection. Review the original item.')


def confirmed_blank(cur,value,snap,order,item,previous):
    """Retire one expired selection only after independent proof it did not persist."""
    from orders_execution import read,POLICY
    from inbox_companion import submission_guard
    receipt=value['product_browser']
    if (not receipt.get('lease_required') or receipt.get('started') is not True
            or receipt.get('client_error') not in (
                'The supplier browser response was interrupted. Verify the saved order before continuing.',
                'The expected Prodigi control did not finish loading.')
            or any(k in value for k in ('product_reselection','submission','browser','write_intent','api_artwork','reset_authorisation'))
            or value.get('hidden') or not value.get('browser_requested') or order.get('status')!='draft'
            or len(order['items'])<2 or item.get('sku') or item!=receipt['blank_item']
            or business(order,item['id'])!=receipt['before']):
        return False
    lease=read(cur,value,'product')
    if (lease.get('policy')!=POLICY or lease.get('kind')!='product'
            or lease.get('claim')!=receipt['token_hash'] or lease.get('stage')!='product-readback'):
        return False
    now=datetime.now(timezone.utc)
    try:
        permitted=datetime.fromisoformat(receipt['permitted_at'])
        seen=datetime.fromisoformat(lease['seen_at'])
        expired=datetime.fromisoformat(lease['lease_until'])
        if not (permitted<=seen<expired<=now and now-permitted>timedelta(minutes=15)):return False
    except (KeyError,TypeError,ValueError):return False
    submission_guard(value)
    digest=blank_digest(snap,order,item)
    if previous.get('digest')!=digest:
        receipt['empty_read']=dict(digest=digest,at=now.isoformat())
        return False
    receipt['empty_read']=previous
    if now-datetime.fromisoformat(previous['at'])<timedelta(seconds=30):return False
    value['product_browser_history']=(value.get('product_browser_history',[])+[deepcopy(receipt)])[-5:]
    value.pop('product_browser')
    value.pop('last_failure',None)
    value.update(product_reselection=dict(digest=digest,at=now.isoformat()),status=WAITING,
        message='Two independent checks confirmed the unchanged blank item. Requesting one fresh product selection.')
    return True


def complete(cur,key,value,stage,*,error='',recover=False):
    receipt=value['product_browser']
    if receipt.get('verified') or missing_window(receipt): return {'status':value['status']}
    # A changed item, failed read or new finish invalidates earlier blank evidence.
    previous=receipt.pop('empty_read',{})
    receipt['client_stage']=stage
    if error:receipt['client_error']=str(error)[:240]
    if missing_window(receipt) and value['status']==ACTIVE:
        if not window_limit(cur,key,value):
            delay=WINDOW_DELAYS[value.get('product_window_recoveries',0)]
            value['product_readback_retry_at']=(datetime.now(timezone.utc)+timedelta(seconds=delay)).isoformat()
            value['message']='Companion could not open an Edge window. Waiting to verify the untouched product before retrying.'
            browser.save(cur,key,value)
        return {'status':value['status']}
    try:
        provider,resolver,_,sandbox=browser.context(key)
        snap,order,item=checked(value,provider,resolver)
        # The Companion hands off sooner when the catalogue obscures the
        # selected row. A supplier GET can still see the old blank briefly.
        # Only reread an unchanged, permitted item. Never repeat the click.
        if (not recover and not sandbox and stage=='product-readback'
                and receipt.get('lease_required') and receipt.get('started') is True
                and not receipt.get('readback_rechecks') and value['status']==ACTIVE):
            for attempt,delay in enumerate((2,5),1):
                if (item.get('sku') or item!=receipt['blank_item']
                        or business(order,item['id'])!=receipt['before']):break
                receipt['readback_rechecks']=attempt
                time.sleep(delay)
                snap,order,item=checked(value,provider,resolver)
        if recover and not item.get('sku') and not sandbox and confirmed_blank(cur,value,snap,order,item,previous):
            browser.save(cur,key,value)
            return {'status':WAITING}
        prep.validate_order(order,snap,value['order_id'],value['item_id'],binding=value.get('consolidation_binding'))
        current_business=business(order,item['id'])
        observed=changed_fields(receipt['before'],current_business)
        before_stable=after_selection_business(receipt['before']);current_stable=after_selection_business(current_business)
        receipt['readback_changed_fields']=changed_fields(before_stable,current_stable)
        receipt['readback_repriced_fields']=[p for p in observed if p.endswith(('.unitPrice.amount','.lineTotal.amount'))]
        if not receipt['started'] or current_stable!=before_stable:
            raise ValueError('The supplier order changed outside the permitted product selection.')
        reset=value.get('reset_authorisation')
        if reset:
            # Select creates a required, empty print-area slot even though the
            # imported blank had assets=[]. It is not an uploaded image. Prove
            # both sides are empty using the same strict slot schema as upload,
            # then pin the newly observed slot for the one-time Save permit.
            assets_changed=reset.get('assets')!=(item.get('assets') or [])
            empty_slot_created=(reset.get('assets')==[]
                and not browser.has_existing_artwork(item))
            reset_changes=changed_fields(
                after_selection_business(business(reset['before'],item['id'])),before_stable)
            receipt['reset_readback_changed_fields']=reset_changes
            blocked=[name for name,changed in (
                ('generation',reset.get('generation')!=value.get('reset_generation')),
                ('used_at',bool(reset.get('used_at'))),
                ('order_id',reset.get('order_id')!=str(order['id'])),
                ('item_id',reset.get('item_id')!=str(item['id'])),
                ('assets',assets_changed and not empty_slot_created)) if changed]
            receipt['reset_readback_blocked_fields']=blocked
            if blocked or reset_changes:
                raise ValueError('The reset authorisation changed before product selection was verified. Review: '
                    +', '.join(['reset.'+p for p in blocked]+reset_changes))
            # This readback proved the permitted product change and pinned every
            # other business field. Carry that exact state into the upload fence.
            reset['before']=browser.business(order,item['id'])
            reset['assets']=deepcopy(item.get('assets') or [])
            if assets_changed:receipt['reset_empty_slot_created']=True
            reset['product_selection_verified_at']=prep.now()
        receipt.update(verified=True,verified_at=prep.now(),sku=item['sku'],colour=(item.get('attributes') or {}).get('color',''))
        value.update(status=browser.WAITING,message='Original Fulfilment product and frame verified. Uploading this edition next, before selecting another product.')
        value.setdefault('history',[]).append(dict(at=prep.now(),event='blank_product_selected',sku=item['sku']))
    except ValueError as error:
        detail=' Companion: '+receipt['client_error'] if receipt.get('client_error') else ''
        value.update(status='Needs review',message='Product selection: '+str(error)+detail)
        prep.record_failure(value,'product_selection.'+stage,value['message'],type(error).__name__)
    browser.save(cur,key,value)
    return {'status':value['status']}


def recheck(user,key,*,allow_expired_blank=False):
    prep.require_user(user)
    with stages.edit(browser.LOCK) as cur:
        value=browser.read(cur,key)
        receipt=value['product_browser']
        # Explicit owner Reset only: retire an expired pre-click handoff after
        # proving the exact original blank item/business is still unchanged.
        # Ordinary readback and polling must never replay an uncertain Select.
        expired=False
        try:expired=(datetime.now(timezone.utc)-datetime.fromisoformat(receipt['permitted_at'])).total_seconds()>900
        except (KeyError,TypeError,ValueError):pass
        if (allow_expired_blank and expired and receipt.get('started') and not receipt.get('verified')
            and value.get('status')=='Needs review' and not any(value.get(k) for k in ('browser','write_intent','submission'))
            and (value.get('last_failure') or {}).get('stage')=='product_selection.product-select'):
            provider,resolver,_,_=browser.context(key)
            _,order,item=checked(value,provider,resolver)
            if not item.get('sku') and item==receipt['blank_item'] and business(order,item['id'])==receipt['before']:
                value.setdefault('product_browser_history',[]).append(deepcopy(receipt))
                value.pop('product_browser');value.pop('last_failure',None)
                value.update(status=WAITING,message='Expired untouched product selection retired for owner Reset.')
                browser.save(cur,key,value)
                return value
        if not receipt['started']:
            value.pop('product_browser')
            value.update(status='Queued',message='Retrying untouched product selection.')
            browser.save(cur,key,value)
        else:
            complete(cur,key,value,'recheck') # Readback only; never repeat an uncertain Select.
        return value


def readback_due(value):
    retry=value.get('product_readback_retry_at')
    if not retry:return True
    try:return datetime.fromisoformat(retry)<=datetime.now(timezone.utc)
    except (TypeError,ValueError):return False


def recover_readbacks(user):
    """Bounded independent readback after Select, never replay the Select click."""
    prep.require_user(user)
    from companion_poll_transaction import connection
    with connection(prep.connect) as c,c.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND COALESCE(value->'signin_wait'->>'state','')<>'waiting'
          AND ((value->>'status'='Selecting product' AND (value->'product_browser'->>'claimed_at'<=%s
                OR (value->'product_browser'->>'lease_required'='true'
                  AND (value->'product_browser'->>'claimed_at')::timestamptz<now()-interval '90 seconds')))
            OR (value->>'status'='Needs review' AND value->'product_browser'->>'lease_required'='true'
                AND value->'product_browser'->>'started'='false'
                AND (value->'product_browser'->>'claimed_at')::timestamptz<now()-interval '90 seconds')
            OR (value->>'status'='Needs review'
              AND (value->'product_browser'->>'started'='true'
               OR (value->'product_browser'->>'started'='false'
                   AND value->'product_browser'->>'client_stage'='product-select'
                   AND value->'product_browser'->>'client_error'='The blank item changed before selection.'))
              AND value->'product_browser'->>'client_stage' IN ('product','product-search','product-select','product-readback')))
          AND NOT COALESCE((value->'product_browser'->>'verified')::boolean,false)
          AND NOT value ? 'submission' AND NOT value ? 'browser'
          AND NOT value ? 'write_intent'
          AND COALESCE(value->'last_failure'->>'code','') NOT IN ('execution.window.RetryExhausted','execution.window.ChangedDraft')
          AND (COALESCE(value->'last_failure'->>'code','')<>'execution.product.RetryExhausted'
            OR COALESCE(value->>'product_delivery_retry_policy','')<>%s
            OR (value->'product_browser'->>'started'='false' AND value->'product_browser'->>'client_stage'='open'
                AND value->'product_browser'->>'client_error'='No current window'
                AND NOT value ? 'product_window_recoveries'))
          AND NOT COALESCE((value->>'hidden')::boolean,false)
          AND (NOT value ? 'product_readback_retry_at' OR value->>'product_readback_retry_at'<=%s)
          ORDER BY updated_at LIMIT 2""",((datetime.now(timezone.utc)-timedelta(minutes=15)).isoformat(),DELIVERY_RETRY_POLICY,prep.now()))
        keys=[r['key'] for r in q.fetchall()]
    return sum(_recover_readback(key) for key in keys)


@stages.stale_result(False)
def _recover_readback(key):
    with stages.edit(browser.LOCK) as q:
        value=browser.read(q,key);receipt=value.get('product_browser') or {}
        if (value.get('signin_wait') or {}).get('state')=='waiting':return False
        expired_unused=False;acknowledged=True
        if value.get('status')==ACTIVE or (value.get('status')=='Needs review' and receipt.get('lease_required') and receipt.get('started') is False):
            if (receipt.get('verified') or type(receipt.get('started')) is not bool
                    or any(k in value for k in ('submission','browser','write_intent'))):return False
            try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds()
            except (KeyError,TypeError,ValueError):return False
            if receipt.get('lease_required'):
                from orders_execution import read as execution_read,alive,POLICY
                lease=execution_read(q,value,'product')
                if age<=90 or alive(value,lease,'product'):return False
                acknowledged=lease.get('policy')==POLICY and lease.get('claim')==receipt.get('token_hash')
            elif age<=900:return False
            from inbox_companion import submission_guard
            try:submission_guard(value)
            except ValueError:return False
            # A vanished MV3 worker may never send finish. Retire only a proven
            # unused permit; a consumed Select gets independent readback only.
            expired_unused=receipt['started'] is False
            receipt['expiry_readback_at']=prep.now()
            if not expired_unused:receipt['client_stage']='product-readback'
            value.update(status='Needs review',message='Expired product selection; checking the same saved draft without repeating Select.')
        if (value.get('status')!='Needs review' or receipt.get('verified')
            or (not expired_unused and receipt.get('client_stage') not in ('product','product-search','product-select','product-readback')) or value.get('submission') or value.get('browser')
            or not readback_due(value)):return False
        count=value.get('product_readback_recoveries',0) if value.get('product_readback_recovery_policy')==READBACK_POLICY else 0
        executed=value.get('product_execution_recoveries',0)
        if value.get('product_delivery_retry_policy')!=DELIVERY_RETRY_POLICY:
            executed=count if acknowledged else 0
        window=expired_unused and missing_window(receipt)
        if window:
            # Acknowledging a job is not proof Edge could open a tab. Require
            # the matching expired lease and the original, still-blank draft.
            try:expired=datetime.fromisoformat(lease['lease_until'])<=datetime.now(timezone.utc)
            except (KeyError,TypeError,ValueError):expired=False
            if (not acknowledged or not expired or lease.get('kind')!='product' or not value.get('browser_requested')
                    or value.get('hidden') or 'api_artwork' in value or 'reset_authorisation' in value
                    or 'product_reselection' in value):
                stop_window_recovery(q,key,value,
                    'Cannot verify the original Edge handoff. Review the draft before continuing.','ChangedDraft')
                return False
            if window_limit(q,key,value):return False
            attempts=value.get('product_window_recoveries',0)
            # Older clients spent the entire budget on open errors. Restore
            # it only when every counted attempt is accounted for.
            history=value.get('product_browser_history',[])
            if not attempts and executed and len(history)==executed and all(map(missing_window,history)):
                executed=0
        elif receipt.get('lease_required') and receipt.get('started') is False and executed>=3:
            value.update(status='Needs review',product_delivery_retry_policy=DELIVERY_RETRY_POLICY,
                product_execution_recoveries=executed,
                message='Product selection could not start after three verified retries. Other orders continue.')
            prep.record_failure(value,'execution.product',value['message'],'RetryExhausted')
            browser.save(q,key,value)
            return False
        value.update(product_readback_recoveries=count+1,product_readback_recovery_policy=READBACK_POLICY,
            product_readback_retry_at=(datetime.now(timezone.utc)+timedelta(seconds=min(900,30*2**min(count,5)))).isoformat())
        if receipt.get('lease_required') and receipt.get('started') is False:
            value.update(product_delivery_retry_policy=DELIVERY_RETRY_POLICY,
                product_execution_recoveries=executed+int(acknowledged and not window))
        if receipt.get('started') is False:
            if not expired_unused and (receipt.get('client_stage')!='product-select'
                    or receipt.get('client_error')!='The blank item changed before selection.'):return False
            provider,resolver,_,_=browser.context(key)
            try:
                snap,order,item=checked(value,provider,resolver)
                unchanged=(not item.get('sku') and item==receipt['blank_item']
                    and business(order,item['id'])==receipt['before'])
                if window:
                    require_confirmed_blank(value,snap,order,item)
                    unchanged=unchanged and order.get('status')=='draft'
            except ValueError:unchanged=False
            if unchanged:
                if window:
                    value['product_window_recoveries']=attempts+1
                    value['product_window_digest']=blank_digest(snap,order,item)
                    value.pop('product_readback_retry_at',None)
                # The durable permit was never issued. Retire its token only
                # after proving the original blank, so a late request cannot
                # select alongside a new handoff. Never replay a consumed permit.
                value['product_browser_history']=(value.get('product_browser_history',[])+[deepcopy(receipt)])[-5:]
                value.pop('product_browser');value.pop('last_failure',None)
                value.update(status=WAITING,message='Unchanged blank item verified after an unavailable permit. Retrying product selection with a fresh handoff.')
            elif window:
                stop_window_recovery(q,key,value,
                    'The draft or artwork changed while Edge was unavailable. Review before continuing.','ChangedDraft')
                return False
            elif expired_unused:
                value.update(message='Expired unused product selection changed; review this same draft before retrying.')
                prep.record_failure(value,'product_selection.expired_unused',value['message'])
            browser.save(q,key,value)
            return unchanged
        if receipt.get('started') is not True:return False
        # Older workers reported only 'product' when the page timed out.
        # A permit is not proof of a click. Only independent readback can advance it.
        if receipt.get('client_stage') in ('product','product-search'):
            receipt['interrupted_stage']=receipt['client_stage']
        # Keep the original receipt and consumed permit for independent proof.
        complete(q,key,value,'product-readback',recover=True)
        if 'product_browser' not in value:return value['status']==WAITING
        if receipt.get('verified'):value.pop('last_failure',None)
        browser.save(q,key,value)
        return receipt.get('verified') is True
