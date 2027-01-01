"""Guarded browser upload handoff. Supplier API access here is read-only.

An authenticated desktop receives one pinned JPG and one exact draft. A durable
permit precedes Save, carrying the pinned SHA256 verified in both extension
contexts. Completion binds the supplier render to its uploaded asset metadata,
verifies placement and compares original bytes when the supplier exposes them.
"""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import hmac
import json
import re
import secrets
from urllib.parse import urlsplit,parse_qs

import prodigi_preparation as prep
import prodigi_stage as stages
from prodigi_client import Client

LOCK = 19721124
WAITING = 'Awaiting browser upload'
READINESS_POLICY='fresh-owned-context-v1'
ORIGINAL_BINDING_POLICY='supplier-transform-provenance-v1'
EXPIRED_SAVE_MESSAGE='Execution lease expired after Save permission; verifying the saved artwork.'


def context(key):
    import re
    import prodigi_sandbox as sandbox
    if re.fullmatch(r'prodigi_prepare:\d+', key):
        return Client(), prep.resolve, prep.browser_artwork_link, False
    if re.fullmatch(r'prodigi_sandbox_test:[a-f0-9-]{36}', key):
        import os
        if os.getenv('SPORTS_CAVE_PRODIGI_SANDBOX_ENABLED','').lower()!='true':
            raise ValueError('Test preparation is disabled; use live Orders.')
        return sandbox.SandboxClient(), sandbox.resolve, lambda s: sandbox.artwork_link(s, key.split(':')[1]), True
    raise ValueError('Unknown Orders handoff.')


def read(cur, key):
    cur.execute('SELECT key,value FROM app_settings WHERE key=%s', (key,))
    row = cur.fetchone()
    if not row or row['value'].get('hidden'):
        raise ValueError('This Orders handoff is unavailable.')
    return row['value']


def save(cur, key, value):
    if isinstance(cur, stages.Stage):
        cur.save(key, value)
        return
    prep.measure_stage(value)
    value['updated_at'] = prep.now()
    cur.execute('''UPDATE app_settings SET value=%s::jsonb,updated_at=now()
        WHERE key=%s AND NOT COALESCE((value->>'hidden')::boolean,false) RETURNING key''',
        (json.dumps(value), key))
    if not cur.fetchone():
        raise ValueError('This handoff was removed.')


def snapshot(value, resolver, sandbox):
    source = resolver(value['allocation_id'])
    expected = value['source_snapshot'] if sandbox else value['snapshot']
    if not prep.same_source(expected,source):
        raise ValueError('The allocated artwork or Fulfilment mapping changed.')
    return value['snapshot']


def price_differences(before, current):
    """Bounded quote diagnostics only; never a replacement business baseline."""
    from decimal import Decimal, InvalidOperation
    import re
    def money(item,key):
        if key not in item:return {'state':'absent'}
        raw=item[key]
        if raw is None:return {'state':'null'}
        if not isinstance(raw,dict) or set(raw)!={'amount','currency'}:return {'state':'invalid'}
        try:amount=Decimal(str(raw['amount']))
        except (InvalidOperation,ValueError):return {'state':'invalid'}
        if not amount.is_finite() or amount<0 or len(str(amount))>40 or not re.fullmatch('[A-Z]{3}',str(raw['currency'])):return {'state':'invalid'}
        return dict(state='quoted',amount=str(amount),currency=raw['currency'])
    old={str(i.get('id')):i for i in before.get('items',[])[:50]}
    result=[]
    for item in current.get('items',[])[:50]:
        iid=str(item.get('id',''))
        if iid not in old or not re.fullmatch('[A-Za-z0-9-]{1,100}',iid):continue
        for key in ('unitPrice','lineTotal'):
            original,latest=money(old[iid],key),money(item,key)
            if original!=latest:result.append(dict(item_id=iid,field=key,before=original,after=latest))
    return result


def business(order, target, *, after_save=False, before=None):
    """Pin everything except this item's artwork and its editor sizing."""
    result = {k:deepcopy(order.get(k)) for k in
        ('id','merchantReference','recipient','shippingMethod','branding','packingSlip','charges')}
    result['items'] = []
    for item in order.get('items', []):
        result['items'].append({k:deepcopy(v) for k,v in item.items()
            if k not in ('status','productionTime') and
            (str(item['id']) != str(target) or k not in
             (('assets','sizing','unitPrice','lineTotal') if after_save else ('assets','sizing')))})
        if after_save:
            # Saving a final image can reprice already-saved siblings too.
            # Only supplier-calculated amounts may vary; currencies, products,
            # quantities and every sibling artwork/placement remain pinned.
            for key in ('unitPrice','lineTotal'):
                money=result['items'][-1].get(key)
                if money is None:result['items'][-1].pop(key,None)
                if isinstance(money,dict):money.pop('amount',None)
                if before is not None and str(item['id'])!=str(target):
                    previous=[i for i in before.get('items',[]) if str(i.get('id'))==str(item['id'])]
                    raw=item.get(key)
                    # GET /orders can omit both supplier-calculated quote fields
                    # after Save. This is artwork readback, not price approval:
                    # preserve the last currency only in this comparison. Fresh
                    # whole-order QA still pins the actual response before Submit.
                    if len(previous)==1 and all(k not in item for k in ('unitPrice','lineTotal')):
                        from decimal import Decimal, InvalidOperation
                        import re
                        quotes=[previous[0].get(k) for k in ('unitPrice','lineTotal')]
                        def valid_quote(q):
                            if not isinstance(q,dict) or set(q)!={'amount','currency'}:return False
                            try:amount=Decimal(str(q['amount']))
                            except (InvalidOperation,ValueError):return False
                            return amount.is_finite() and amount>=0 and bool(re.fullmatch('[A-Z]{3}',str(q['currency'])))
                        if all(valid_quote(q) for q in quotes) and quotes[0]['currency']==quotes[1]['currency']:
                            result['items'][-1][key]={'currency':previous[0][key]['currency']}
                    if len(previous)==1 and previous[0].get(key) is None and isinstance(raw,dict):
                        # The first artwork can make previously unpriced siblings
                        # acquire calculated prices. Existing currencies stay pinned.
                        from decimal import Decimal, InvalidOperation
                        import re
                        try:amount=Decimal(str(raw.get('amount')))
                        except InvalidOperation:amount=Decimal('NaN')
                        if (set(raw)=={'amount','currency'} and amount.is_finite() and amount>=0
                                and re.fullmatch('[A-Z]{3}',str(raw.get('currency','')))):
                            result['items'][-1].pop(key,None)
    return result


EMPTY_HOLD_REVIEW=('Artwork requires an unpaid editable draft or pause window with no production history. '
                   'Supplier status: on_hold; update: True; resume: True; charges: False; shipments: False; issues: True.')


MISSING_HOLD_REVIEW='Prodigi hold requires review (fulfilment_issue, missing asset reference). No artwork Save authorised.'


def missing_asset_hold(order,*,reviewed=False):
    """Recognise only one missing default image on a single-item paused import."""
    issues=order.get('issues')
    if (order.get('status') not in ('paused','on_hold') or len(order.get('items') or [])!=1
            or not isinstance(issues,list) or len(issues)!=1 or not isinstance(issues[0],dict)):
        return False
    issue=issues[0]
    if (str(issue.get('field') or '').lower() not in ('','order','items','items[0]','items[0].assets','items[0].assets.value','items[0].assets[0].url')
            or str(issue.get('printArea') or '').lower() not in ('','default')):
        return False
    if issue.get('code')=='asset_missing':return True
    if issue.get('code')!='fulfilment_issue':return False
    # Compare the validation code, item index and field, independent of
    # punctuation, line breaks or a trailing transport status. Never match
    # by substring or accept an additional validation field.
    message=str(issue.get('message') or '').strip().lower()
    if len(message)>512:return False
    tokens=re.findall(r'\w+',message.replace('\\n',' ').replace('\\r',' '))
    # An opaque suffix is not self-authorising. Only an independent dashboard
    # review for the exact held item and original can confirm this shape.
    parts=re.findall(r'[a-z0-9]+',message)
    if (reviewed and len(parts)==7 and parts[:6]==['validationfailed','items','0','assets','value','missingrequiredassets']
            and len(parts[-1])==16 and (parts[-1]=='submissionfailed' or not re.search(
                'payment|address|declin|charge|fraud|cancel|shipping|failed',parts[-1]))):
        return True
    if tokens[:3]==['order','submission','failed']:tokens=tokens[3:]
    if tokens[:1]==['detail']:tokens=tokens[1:]
    if tokens[:1]==['validationfailed']:tokens=tokens[1:]
    if tokens==['missingrequiredassets']:return True
    if tokens[:3]!=['items','0','assets']:return False
    tokens=tokens[3:]
    if tokens[:1]==['value']:tokens=tokens[1:]
    if len(tokens)==2 and (tokens[-1].isdecimal() or tokens[-1] in ('error','failed','validation','n','r','br')):
        tokens.pop()
    return tokens==['missingrequiredassets']


def reviewed_missing_slot(value,order):
    """Time-bounded readback evidence never grants a Save or submission."""
    review=value.get('missing_slot_review') or {}
    api=value.get('api_artwork') or {}
    try:
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(review['at'])).total_seconds()
    except (KeyError,TypeError,ValueError):return False
    return bool(0<=age<=1800 and review.get('reason')=='items[0].assets.value: MissingRequiredAssets'
        and review.get('order_id')==str(order.get('id'))==value.get('order_id')
        and review.get('item_id')==value.get('item_id')
        and review.get('generation')==value.get('reset_generation') and value.get('reset_generation')
        and review.get('asset_id')==api.get('asset_id') and api.get('asset_id')
        and review.get('source_sha256')==api.get('source_sha256') and api.get('source_sha256')
        and not (value.get('browser') or {}).get('started'))


def held_save_receipt(value):
    """Only a consumed, held, byte-bound permit can reconcile a stale issue."""
    receipt=value.get('browser') or {}
    api=value.get('api_artwork') or {}
    sha=api.get('source_sha256')
    return bool(receipt.get('started') is True and receipt.get('hold_verified_at')
        and receipt.get('save_permitted_at') and receipt.get('api_original_fallback') is True
        and api.get('phase')=='browser_fallback' and not value.get('submission')
        and receipt.get('retained_asset_id')==api.get('asset_id') and api.get('asset_id')
        and sha and sha==receipt.get('retained_original_sha256')==receipt.get('companion_sha256')
        and sha==(value.get('snapshot') or {}).get('output',{}).get('sha256'))


def checked(value, provider, resolver, sandbox, *, readback=False):
    snap = snapshot(value, resolver, sandbox)
    order = provider.order(value['order_id'])
    validation=order
    if not sandbox and order.get('issues') and (value.get('missing_save_recovery') or {}).get('recovered_at'):
        from prodigi_api_artwork import confirmed_empty_target,FALLBACK_POLICY
        api=value.get('api_artwork') or {}
        consumed=readback and held_save_receipt(value)
        if not missing_asset_hold(order,reviewed=consumed or reviewed_missing_slot(value,order)):
            issues=order.get('issues')
            issue=issues[0] if isinstance(issues,list) and len(issues)==1 and isinstance(issues[0],dict) else {}
            category=issue.get('code')
            if category not in ('asset_missing','fulfilment_issue','payment_required'):category='other or multiple'
            marker='missing asset reference' if 'missingrequiredassets' in str(issue.get('message')).lower() else 'no missing asset reference'
            raise ValueError(f'Prodigi hold requires review ({category}, {marker}). No artwork Save authorised.')
        # Only the repair may address this exact issue. Keep the real response
        # intact for all verification, QA, submission and status tracking.
        if (api.get('phase')=='browser_fallback' and (api.get('browser_fallback') or {}).get('policy')==FALLBACK_POLICY
                and (consumed or confirmed_empty_target(value,api,order,order['items'][0]))):
            validation={**order,'issues':[]}
        elif not (value.get('browser') or {}).get('started'):
            raise ValueError('Held artwork no longer matches the two empty checks. Review the same supplier item.')
    item = prep.validate_order(validation, snap, value['order_id'], value['item_id'],binding=value.get('consolidation_binding'))
    if order.get('charges'):
        raise ValueError('This order has charges; browser preparation stopped.')
    return snap, order, item


def verified_sibling_baseline(cur,value,order,target,provider,resolver):
    """Read back a sibling's separately permitted, verified JPG; never write it."""
    before=deepcopy(value['browser']['before'])
    verified=[]
    for previous in before.get('items',[]):
        item_id=str(previous.get('id'))
        if item_id==str(target):continue
        current=[i for i in order.get('items',[]) if str(i.get('id'))==item_id]
        if len(current)!=1:continue  # The normal whole-order fence rejects it.
        current=current[0]
        if all(previous.get(k)==current.get(k) for k in ('assets','sizing')):continue
        cur.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'order_id'=%s AND value->>'item_id'=%s
            AND NOT COALESCE((value->>'hidden')::boolean,false) LIMIT 2""",
            (str(order['id']),item_id))
        rows=cur.fetchall()
        if len(rows)!=1:raise ValueError('Changed sibling artwork has no unique verified handoff.')
        sibling=rows[0]['value'];receipt=sibling.get('browser') or {}
        if (receipt.get('started') is not True or receipt.get('verified') is not True
                or sibling.get('allocation_id')==value['allocation_id']):
            raise ValueError('Changed sibling artwork has not passed its own Save verification.')
        snap=snapshot(sibling,resolver,False)
        prep.validate_order(order,snap,sibling['order_id'],sibling['item_id'],binding=sibling.get('consolidation_binding'))
        assets=current.get('assets') or []
        if (len(assets)!=1 or assets[0].get('printArea')!='default'
                or receipt.get('original_sha256')!=snap['output']['sha256']):
            raise ValueError('Changed sibling artwork does not match its verified source.')
        if receipt.get('api_artwork'):
            from prodigi_api_artwork import verify_saved
            if not verify_saved(provider,current,sibling.get('api_artwork') or {},snap):
                raise ValueError('Changed sibling API artwork differs from its verified source.')
            asset_id=receipt['original_asset_id']
        else:
            asset_id,bytes_verified=verify_original(provider,original_file(assets[0]['url'],snap['dimensions']),
                receipt['filename'],snap['output'],snap['dimensions'],
                **({'asset_id':receipt['retained_asset_id']} if receipt.get('retained_asset_id') else {}))
            if bytes_verified is not True:
                from prodigi_client import ReadUnavailable
                raise ReadUnavailable('Changed sibling original is not yet downloadable.')
        if asset_id!=receipt.get('original_asset_id'):
            raise ValueError('Changed sibling artwork is a different supplier asset.')
        # Only the separately verified artwork/fit may advance. SKU, quantity,
        # address, shipping, charges and other business fields remain pinned.
        for key in ('assets','sizing'):
            if key in current:previous[key]=deepcopy(current[key])
            else:previous.pop(key,None)
        verified.append(item_id)
    return before,verified


def verified_sibling_progress(cur,value,order,target,provider,resolver):
    """Prove product selection first, then independently prove saved artwork."""
    from prodigi_reset import selected_sibling_baseline
    before,selected=selected_sibling_baseline(cur,value,order,target,resolver,
        before=value['browser']['before'],product_changes_only=True)
    before,verified=verified_sibling_baseline(cur,
        {**value,'browser':{**value['browser'],'before':before}},order,target,provider,resolver)
    return before,verified,selected


def has_existing_artwork(item):
    """Prodigi creates a required print-area slot before a file is attached."""
    assets=item.get('assets') or []
    if not assets:return False
    if not isinstance(assets,list) or len(assets)!=1 or not isinstance(assets[0],dict):return True
    slot=assets[0]
    empty=(set(slot)=={'id','printArea','status','pageCount','required'} and isinstance(slot['id'],str) and bool(slot['id'])
        and slot['printArea']=='default' and slot['status']=='NotYetDownloaded' and slot['required'] is True
        and type(slot['pageCount']) is int and slot['pageCount']==0)
    return not empty


@stages.stale_result(None)
def claim(*,exact_item_supported=False,reset_supported=False,upload_recovery_supported=False,preserve_editor_supported=False,preferred_order='',lease_supported=False,retained_upload_supported=False,api_fallback_supported=False,hold_supported=False):
    import os
    from prodigi_reset import RETRY_MESSAGES
    from prodigi_api_artwork import ATTACHMENT_CHANGED
    with stages.edit(LOCK) as cur:
        cur.execute('''SELECT key,value FROM app_settings WHERE
            (key LIKE 'prodigi_prepare:%%' OR key LIKE 'prodigi_sandbox_test:%%')
            AND (key LIKE 'prodigi_prepare:%%' OR %s)
            AND (value->>'status'=%s OR value->>'status'='Awaiting API original attachment' OR (value->>'status'='Needs review'
                AND value ? 'reset_authorisation' AND (value->>'message'=ANY(%s)
                  OR (value->>'message'=ANY(%s) AND value->'api_artwork'->>'phase'='browser_fallback'
                    AND value->'reset_authorisation'->>'recovery_policy'='confirmed-empty-reset-save-v1'
                    AND value->'missing_save_recovery'->>'attempts'='1'
                    AND NOT value ? 'browser' AND NOT value ? 'submission'))))
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            ORDER BY CASE WHEN value->>'order_id'=%s THEN 0 ELSE 1 END,
              CASE WHEN value->'product_browser'->>'verified'='true' THEN 0 ELSE 1 END,
              updated_at LIMIT 20''', (os.getenv('SPORTS_CAVE_PRODIGI_SANDBOX_ENABLED','').lower()=='true',WAITING,list(RETRY_MESSAGES),[ATTACHMENT_CHANGED,EMPTY_HOLD_REVIEW,MISSING_HOLD_REVIEW],preferred_order))
        for row in cur.fetchall():
            key, value = row['key'], row['value']
            if key.startswith('prodigi_prepare:'):
                from orders_api_artwork import routed
                if routed(value,cur):continue
            from prodigi_units import pending_root,awaiting_units
            if pending_root(cur,value) or awaiting_units(cur,value):continue
            if key.startswith('prodigi_sandbox_test:'):
                import os
                if os.getenv('SPORTS_CAVE_PRODIGI_SANDBOX_ENABLED','').lower()!='true':continue
            if key.startswith(prep.PREFIX) and not value.get('browser_requested'):
                continue  # Old requests cannot be activated by enabling the new worker.
            provider, resolver, link, sandbox = context(key)
            if not sandbox and os.getenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','').lower() != 'true':
                continue
            if value.get('browser') or value.get('write_intent'):
                continue  # An uncertain upload is never automatically repeated.
            if value['status']=='Needs review' and 'submission' in value:continue
            recovery=value.get('upload_recovery')
            api_fallback=(value.get('api_artwork') or {}).get('browser_fallback')
            stranded=value.get('status')=='Needs review' and value.get('message') in (ATTACHMENT_CHANGED,EMPTY_HOLD_REVIEW,MISSING_HOLD_REVIEW)
            if stranded and (sandbox or not api_fallback or not recovery):continue
            if value.get('status')=='Awaiting API original attachment' and not api_fallback:continue
            if api_fallback and not (api_fallback_supported and retained_upload_supported and exact_item_supported):continue
            if recovery and (not upload_recovery_supported or not exact_item_supported):continue
            if recovery and recovery.get('preserve_existing_editor') and not preserve_editor_supported:continue
            try:
                snap, order, item = checked(value, provider, resolver, sandbox)
                if not sandbox and order.get('status') in ('paused','on_hold') and not (hold_supported and exact_item_supported):
                    continue
                from prodigi_initial_artwork import require_current
                require_current(value,snap)
                if not sandbox and value.get('reset_authorisation'):
                    from prodigi_reset import advance_authorisation,replacement_allowed
                    if value['status']=='Needs review':
                        # The original unused owner Reset is still authoritative.
                        # A failed readback leaves it stopped; no new generation,
                        # supplier write or Save permit is inferred from a message.
                        try:advance_authorisation(cur,value,order,item,provider,resolver)
                        except ValueError:continue
                        if not replacement_allowed(value,order,item):
                            if stranded:raise ValueError('The recovered supplier item changed. Review its artwork before continuing.')
                            continue
                    else:advance_authorisation(cur,value,order,item,provider,resolver)
                replace=has_existing_artwork(item)
                if (recovery and not sandbox and not replace
                        and recovery.get('source_sha256')==snap['output']['sha256']
                        and (item.get('assets') or [])==recovery.get('empty_slots')
                        and business(order,item['id'])!=recovery.get('before')):
                    from prodigi_upload_recovery import verified_baseline
                    baseline,verification=verified_baseline(cur,value,order,item,provider,resolver,before=recovery['before'])
                    recovery.update(before=baseline,verification=verification)
                if recovery and (sandbox or replace or recovery.get('source_sha256')!=snap['output']['sha256']
                        or business(order,item['id'])!=recovery.get('before')
                        or (item.get('assets') or [])!=recovery.get('empty_slots')):
                    raise ValueError('The empty upload recovery draft changed; review this same order.')
                reused_asset=None
                if api_fallback:
                    from prodigi_api_artwork import fallback_original
                    reused_asset=fallback_original(value,provider,snap,order,item)
                if recovery and recovery.get('asset_id'):
                    from prodigi_upload_recovery import reusable_asset
                    reused_asset=reusable_asset(provider,recovery['filename'],snap)
                    if reused_asset!=recovery['asset_id']:
                        raise ValueError('The verified library upload changed before recovery.')
                if replace:
                    from prodigi_reset import replacement_allowed
                    if not replacement_allowed(value,order,item):raise ValueError('Existing supplier artwork requires an explicit full Reset.')
                    if not reset_supported or not exact_item_supported:continue
                # Reset can follow an upload that never reached Save. Its empty
                # supplier slot is not replacement artwork, but the owner still
                # authorised clearing this exact unchanged worker editor.
                reset_empty=False
                if not replace and not sandbox and value.get('reset_authorisation'):
                    from prodigi_reset import replacement_allowed
                    if not replacement_allowed(value,order,item):
                        raise ValueError('The exact reset draft changed; review it before clearing its editor.')
                    if not exact_item_supported or not reset_supported:continue
                    reset_empty=True
                colour = (item.get('attributes') or {}).get('color','')
                matches = [i for i in order['items'] if i.get('sku') == item['sku'] and
                    (i.get('attributes') or {}).get('color','').casefold() == colour.casefold()]
                if len(matches) != 1 and not exact_item_supported:
                    raise ValueError('Identical supplier rows cannot be distinguished in the browser; review manually.')
                url, _ = link(snap)
                token = secrets.token_urlsafe(32)
                value.update(status='Browser uploading',message=('Companion is attaching the verified library original without uploading another file.'
                    if api_fallback else 'Companion is uploading artwork. Payment and production remain manual.'))
                filename=f'SC-{value["allocation_id"]}-{snap["job_id"][:16]}-{prep.digest(token)[:8]}.jpg'
                if reused_asset:filename=value['api_artwork']['name'] if api_fallback else recovery['filename']
                value['browser'] = dict(token_hash=prep.digest(token), started=False,filename=filename,
                    before=business(order,item['id']),empty_slots=deepcopy(item.get('assets') or []), claimed_at=prep.now(), environment=provider.mode)
                hold_required=not sandbox and order.get('status') in ('paused','on_hold')
                if hold_required:value['browser']['hold_required']=True
                if reused_asset:value['browser']['library_asset_id']=reused_asset
                if api_fallback:value['browser']['api_original_fallback']=True
                if retained_upload_supported and not sandbox:value['browser']['retained_original_required']=True
                if lease_supported:value['browser']['lease_required']=True
                save(cur,key,value)
                host = 'sandbox-beta-dashboard.pwinty.com' if sandbox else 'dashboard.prodigi.com'
                return dict(key=key,token=token,environment=provider.mode,order_id=value['order_id'],
                    item_id=value['item_id'],reference=order['merchantReference'],sku=item['sku'],colour=colour,
                    order_url=f'https://{host}/orders/{value["order_id"]}/detail',artwork_url=url,
                    sha256=snap['output']['sha256'],bytes=snap['output']['bytes'],dimensions=snap['dimensions'],
                    filename=filename,exact_item=exact_item_supported,
                    **({'hold_required':True} if hold_required else {}),
                    **({'retain_original':True} if retained_upload_supported and not sandbox else {}),
                    **({'lease_required':True} if lease_supported else {}),
                    **({'fresh_empty_item':True} if recovery else {}),
                    **({'preserve_existing_editor':True} if recovery and recovery.get('preserve_existing_editor') else {}),
                    **({'library_asset_id':reused_asset} if reused_asset else {}),
                    **({'api_original_fallback':True} if api_fallback else {}),
                    **({'selected_empty_product':True} if not sandbox and exact_item_supported and not replace
                       and (value.get('product_browser',{}).get('verified') is True or reset_empty) else {}),
                    **({'replace_artwork':True} if replace else {}))
            except Exception as error:
                if stranded and str(error) in (ATTACHMENT_CHANGED,EMPTY_HOLD_REVIEW,MISSING_HOLD_REVIEW):
                    error=ValueError('The API original no longer matches the confirmed empty item. Review the retained artwork.')
                value.update(status='Needs review',message=str(error) if isinstance(error,ValueError)
                    else 'Browser preparation could not be verified. No order was submitted.')
                save(cur,key,value)
        return None


def authorised(cur,key,token):
    value = read(cur,key)
    browser = value.get('browser') or {}
    if not hmac.compare_digest(browser.get('token_hash',''),prep.digest(token)):
        raise PermissionError('Orders handoff token rejected.')
    return value


def permit(key,token,sha256,asset_id=None,held_order=None):
    provider,resolver,_,sandbox = context(key)
    with stages.edit(LOCK) as cur:
        value=authorised(cur,key,token)
        from prodigi_units import require_available
        require_available(cur,value)
        browser=value['browser']
        from orders_execution import require as require_execution
        require_execution(cur,key,'artwork',token,value)
        if browser['started'] or value['status']!='Browser uploading' or (value.get('signin_wait') or {}).get('state')=='waiting':
            raise ValueError('This Save permit has already been used. Recheck manually.')
        age=datetime.now(timezone.utc)-datetime.fromisoformat(browser['claimed_at'])
        if age.total_seconds()>900:
            raise ValueError('The browser handoff expired before Save.')
        snap,order,item=checked(value,provider,resolver,sandbox)
        from prodigi_initial_artwork import require_current
        require_current(value,snap)
        if value.get('merge_pending'):
            from prodigi_consolidation import check_write
            check_write(value,provider,resolver)
        if not sandbox and (browser.get('hold_required') or order.get('status') in ('paused','on_hold')):
            if order.get('status') not in ('paused','on_hold') or held_order!=str(order['id']):
                raise ValueError('Confirm an indefinite pause on this exact Prodigi order before editing artwork.')
            browser['hold_verified_at']=prep.now()
        if sha256!=snap['output']['sha256']:
            raise ValueError('The companion did not verify this exact numbered JPG.')
        from prodigi_reset import replacement_allowed
        if ((has_existing_artwork(item) and not replacement_allowed(value,order,item)) or (item.get('assets') or [])!=browser.get('empty_slots',[])
                or business(order,item['id'])!=browser['before']):
            raise ValueError('The supplier order changed before Save.')
        if browser.get('library_asset_id'):
            if browser.get('api_original_fallback'):
                from prodigi_api_artwork import fallback_original
                retained=fallback_original(value,provider,snap,order,item)
            else:
                from prodigi_upload_recovery import reusable_asset
                retained=reusable_asset(provider,browser['filename'],snap)
            if retained!=browser['library_asset_id']:
                raise ValueError('The recovered library JPG changed before Save.')
        if browser.get('retained_original_required'):
            from prodigi_retained_original import verify
            retained=verify(provider,asset_id,browser['filename'],snap)
            if browser.get('api_original_fallback') and retained!=browser.get('library_asset_id'):
                raise ValueError('The selected original differs from the verified API original.')
            # Recheck after original-file I/O before consuming the Save permit.
            latest_snap,latest_order,latest_item=checked(value,provider,resolver,sandbox)
            if (latest_order.get('status')!=order.get('status') or latest_snap!=snap or business(latest_order,item['id'])!=business(order,item['id'])
                    or latest_item.get('assets')!=item.get('assets') or latest_item.get('sizing')!=item.get('sizing')):
                raise ValueError('The supplier order changed while verifying the retained original.')
            require_execution(cur,key,'artwork',token,value)
            browser.update(retained_asset_id=retained,retained_original_sha256=sha256)
        browser.update(started=True,save_permitted_at=prep.now(),companion_sha256=sha256)
        if value.get('reset_authorisation'):value['reset_authorisation']['used_at']=prep.now()
        save(cur,key,value)  # Commit before the browser is permitted to Save.
    return {'permitted':True}


def original_file(url,dimensions):
    """Prodigi's dashboard asset is a render URL containing its original source."""
    import re
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.hostname!='productimagegenerator.services.prodigi.com' or parsed.path!='/render/':
        raise ValueError('The supplier print-image generator is not recognised.')
    query=parse_qs(parsed.query)
    if any(len(v)!=1 for v in query.values()):
        raise ValueError('Ambiguous supplier print-image settings.')
    params={k:v[0] for k,v in query.items()}
    fixed={'product_id':'edit','print_image':'true','format':'png','debug':'false',
           'rotate':'0','translate':'0,0','border':'0px','tile':'false'}
    if any(params.get(k)!=v for k,v in fixed.items()) or set(params)!=set(fixed)|{'image','scale','variant'}:
        raise ValueError('Supplier crop, rotation or border requires manual review.')
    match=re.fullmatch(r'cover:(\d+)x(\d+)',params['variant'])
    if not match or len(dimensions)!=2 or not all(type(n) is int and n>0 for n in dimensions):
        raise ValueError('Supplier output geometry is unavailable.')
    width,height=map(int,match.groups()); sw,sh=dimensions
    import math
    scale=float(params['scale'])
    expected=min(width/sw,height/sh)/max(width/sw,height/sh)
    if not math.isfinite(scale) or not 100<=width<=50000 or not 100<=height<=50000 or (width>height)!=(sw>sh) or abs(scale-expected)>0.0001:
        raise ValueError('Supplier placement is not the verified full-image fit.')
    source=urlsplit(params['image'])
    if source.scheme!='https' or source.hostname!='live-services.pwinty.com' or source.username or source.password or source.port not in (None,443):
        raise ValueError('Supplier original artwork source is not recognised.')
    return params['image']


class OriginalMismatch(ValueError):
    """Downloaded original bytes differ; never approval to attach or submit."""
    def __init__(self,message,**diagnostics):
        super().__init__(message)
        # Deliberately exclude URLs, headers, response bodies and credentials.
        self.read_diagnostics={k:v for k,v in diagnostics.items() if k in
            ('reason','http_status','content_type','declared_bytes','actual_bytes','expected_bytes','actual_sha256','expected_sha256')}


def verify_file(url,output,*,samples=None):
    import requests
    parsed=urlsplit(url)
    # Only supplier originals; never fetch a caller-supplied URL or redirect.
    host=parsed.hostname or ''
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443) or not (
        host.endswith('.blob.core.windows.net') or host=='live-services.pwinty.com'):
        raise ValueError('Supplier original-file location is not approved for verification.')
    read_headers={'Cache-Control':'no-cache','Pragma':'no-cache'}
    response=requests.get(url,stream=True,timeout=(5,90),allow_redirects=False,headers=read_headers)
    if response.status_code==302 and host=='live-services.pwinty.com':
        target=response.headers.get('Location',''); response.close()
        parsed=urlsplit(target)
        if (parsed.scheme!='https' or not (parsed.hostname or '').endswith('.blob.core.windows.net')
            or parsed.username or parsed.password or parsed.port not in (None,443)):
            raise ValueError('Supplier original-file redirect is not approved.')
        response=requests.get(target,stream=True,timeout=(5,90),allow_redirects=False,headers=read_headers)
    from contextlib import ExitStack
    with response, ExitStack() as resources:
        if response.status_code==404:
            return False  # The asset API sometimes reports an unavailable raw-original URL.
        if response.status_code in (429,500,502,503,504):
            from prodigi_client import ReadUnavailable
            raise ReadUnavailable('Supplier original download is temporarily unavailable; saved artwork will be rechecked.')
        if response.status_code!=200:
            raise ValueError('The supplier original artwork is not available for verification.')
        headers=getattr(response,'headers',{}) or {}
        content_type=str(headers.get('Content-Type','')).split(';',1)[0].strip().lower()
        if not re.fullmatch(r'[a-z0-9.+/-]{1,100}',content_type):content_type='unknown'
        raw_length=str(headers.get('Content-Length',''))
        declared=int(raw_length) if raw_length.isdigit() and len(raw_length)<13 else None
        diagnostics=dict(http_status=200,content_type=content_type,declared_bytes=declared,
            expected_bytes=output['bytes'],expected_sha256=output['sha256'])
        if declared is not None and headers.get('Content-Encoding','identity').lower() in ('','identity') and declared!=output['bytes']:
            raise OriginalMismatch('Supplier artwork declared size differs from this numbered JPG.',reason='declared_size',actual_bytes=None,**diagnostics)
        total=0; digest=hashlib.sha256();header=bytearray();actual_dimensions=None
        if samples is not None:
            from tempfile import SpooledTemporaryFile
            captured=resources.enter_context(SpooledTemporaryFile(max_size=1024*1024))
        for block in response.iter_content(1024*1024):
            total+=len(block)
            if total>output['bytes']:
                raise OriginalMismatch('Supplier artwork bytes differ from this numbered JPG.',reason='oversized_body',actual_bytes=total,**diagnostics)
            digest.update(block)
            if samples is not None:captured.write(block)
            if output.get('expected_dimensions') and actual_dimensions is None:
                header.extend(block)
                if len(header)>8*1024*1024:raise ValueError('The supplier JPEG header is too large to verify.')
                from prodigi_jpeg_header import dimensions as jpeg_dimensions
                actual_dimensions=jpeg_dimensions(header)
                if actual_dimensions is not None:header.clear()
        if total!=output['bytes'] or digest.hexdigest()!=output['sha256']:
            raise OriginalMismatch('Supplier artwork does not match the exact archived numbered JPG.',
                reason='short_body' if total<output['bytes'] else 'different_bytes',actual_bytes=total,actual_sha256=digest.hexdigest(),**diagnostics)
        if output.get('expected_dimensions') and actual_dimensions!=output['expected_dimensions']:
            raise ValueError('Supplier JPEG dimensions differ from the archived numbered JPG.')
        if samples is not None:
            from PIL import Image
            from prodigi_print_transport import sample
            with captured:
                captured.seek(0)
                with Image.open(captured) as image:
                    samples.append(sample(image))
    return True


def verified_print_transform(provider,asset_id,source,*,dimensions=None,samples=None):
    """A dashboard transform is not the uploaded JPEG's original bytes.

    Bind the exact saved source through the official read-only transformation
    list. Legacy dashboard rows omit purpose/format; their immutable ID,
    owning asset, ready status and exact production URL still identify them.
    """
    import re
    wanted=urlsplit(source)
    match=re.fullmatch(r'/image-library/transform/([A-Za-z0-9~_-]{1,100})/image',wanted.path)
    if not match:return False
    query=parse_qs(wanted.query,keep_blank_values=True)
    if (wanted.scheme!='https' or wanted.hostname!='live-services.pwinty.com'
            or wanted.username or wanted.password or wanted.port not in (None,443)
            or set(query)!={'access_token','preview'} or query['preview']!=['false']
            or len(query['access_token'])!=1 or not query['access_token'][0]):
        raise ValueError('The supplier production transformation is not recognised.')
    matches=[]
    for row in provider.asset_transformations(asset_id):
        actual=urlsplit(row.get('url',''))
        if (row.get('id')==match[1] and str(row.get('assetId'))==asset_id
                and row.get('status')=='ready' and row.get('purpose') in (None,'print')
                and not actual.username and not actual.password and actual.port in (None,443)
                and (actual.scheme,actual.hostname,actual.path)==(wanted.scheme,wanted.hostname,wanted.path)):
            matches.append(row)
    if len(matches)!=1:
        raise ValueError('The print image could not be bound to one original uploaded asset.')
    # A "ready" transformation record can still serve HTTP 204 with no pixels.
    # Its owning original and its downloadable production image are separate proofs.
    from prodigi_print_transport import download
    download(source,dimensions=dimensions,**({'samples':samples} if samples is not None else {}))
    return True


def verify_original(provider,source,filename,output,dimensions,*,asset_id=None,compare_pixels=False):
    # v5 list responses may omit URLs. GET returns a fresh original-file link,
    # which need not have the dashboard source's hostname/path. Never equate a
    # filename or metadata match with proof of that source's identity.
    wanted=urlsplit(source)
    candidates=[];named=[]
    assets=[provider.asset(asset_id)] if asset_id else provider.assets()
    for asset in assets:
        if asset_id and asset.get('id')!=asset_id:
            raise ValueError('Supplier retained-original identity changed during verification.')
        if asset.get('name') not in (filename,filename.removesuffix('.jpg')):
            continue
        detail=asset if asset_id else provider.asset(asset['id']);actual=urlsplit(detail.get('url',''))
        if str(detail.get('id',asset['id']))!=str(asset['id']):
            raise ValueError('Supplier original-file identity changed during verification.')
        named.append((asset,detail))
        if (actual.scheme,actual.hostname,actual.path)==(wanted.scheme,wanted.hostname,wanted.path):
            candidates.append((asset,detail))
    byte_binding=False
    if not candidates and len(named)==1:
        # URL aliases can only bind through two independent exact-byte reads.
        # A 404/metadata-only result never authorises this fallback.
        asset,detail=named[0]
        candidates=[(asset,detail)];byte_binding=True
    if len(candidates)!=1:
        import logging
        logging.getLogger(__name__).warning('ORDERS_ORIGINAL_BINDING named=%d matched=%d',len(named),len(candidates))
        raise ValueError('The print image could not be bound to one original uploaded asset.')
    asset,detail=candidates[0]
    # A pinned GET omits the listing's sizeBytes field. Its complete original
    # stream must prove the count and SHA; legacy list metadata stays required.
    stream_size=asset_id is not None and asset.get('sizeBytes') is None
    if (not stream_size and asset.get('sizeBytes')!=output['bytes']) or asset.get('mimeType')!='image/jpeg':
        raise ValueError('Supplier original-file metadata differs from the archived JPG.')
    dims=asset.get('dimensions') or {}
    stream_dimensions=asset_id is not None and asset.get('dimensions') is None and asset.get('status')=='ready'
    if not stream_dimensions and [dims.get('widthPx'),dims.get('heightPx')]!=dimensions:
        raise ValueError('Supplier uploaded-image dimensions differ from the archived JPG.')
    original_url=detail.get('url') or asset.get('url')
    if not original_url:
        raise ValueError('The supplier original artwork is not available for verification.')
    samples=[] if compare_pixels else None
    transformed=byte_binding and verified_print_transform(provider,str(asset['id']),source,dimensions=dimensions,
        **({'samples':samples} if compare_pixels else {}))
    if byte_binding and not transformed and verify_file(source,output) is not True:
        import logging
        logging.getLogger(__name__).warning('ORDERS_ORIGINAL_BINDING source_unavailable embedded_asset_id=%s',
            str(asset['id']) in wanted.path.split('/'))
        raise ValueError('The print image could not be bound to one original uploaded asset.')
    raw_verified=bool(verify_file(original_url,{**output,'expected_dimensions':dimensions} if stream_dimensions else output,
        **({'samples':samples} if compare_pixels and transformed else {})))
    if raw_verified and compare_pixels and transformed:
        from prodigi_print_transport import compare_prints
        compare_prints(samples[1],samples[0])
    if (byte_binding or stream_size) and not raw_verified:
        raise ValueError('The print image could not be bound to one original uploaded asset.')
    return str(asset['id']),raw_verified


def finish(key,token,stage='readback',error='',error_code=''):
    import re
    from orders_execution_errors import ACK_UNAVAILABLE_CODE
    if error_code and (error_code!=ACK_UNAVAILABLE_CODE or stage!='download'
            or not re.fullmatch(r'prodigi_prepare:[1-9][0-9]*',key)):
        raise ValueError('Unknown execution failure receipt.')
    return _finish(key,lambda cur:authorised(cur,key,token),stage,error,error_code)


def recheck(user,key):
    """Staff can re-read an uncertain Save; this never issues another permit."""
    prep.require_user(user)
    def saved(cur):
        value=read(cur,key)
        if not (value.get('browser') or {}).get('started'):
            raise ValueError('No permitted Save exists to recheck.')
        return value
    return _finish(key,saved,'readback')


def resume_unstarted(user,key):
    """Retry only a proved untouched item; never repeat an uncertain Save."""
    prep.require_user(user)
    provider,resolver,_,sandbox=context(key)
    with stages.edit(LOCK) as cur:
        value=read(cur,key);receipt=value.get('browser') or {}
        if receipt.get('started') is not False or value.get('submission'):
            raise ValueError('Only an upload stopped before its Save permit can restart.')
        _,order,item=checked(value,provider,resolver,sandbox)
        if (has_existing_artwork(item) or (item.get('assets') or [])!=receipt.get('empty_slots',[])
                or business(order,item['id'])!=receipt['before']):
            raise ValueError('The supplier item changed. Preserve it and recheck instead of uploading again.')
        from prodigi_upload_recovery import clear_deferred_retry
        clear_deferred_retry(value)
        value.setdefault('browser_history',[]).append({k:receipt.get(k) for k in
            ('claimed_at','filename','started','last_stage')})
        value.pop('browser',None);value.pop('last_failure',None)
        value.update(status=WAITING,message='Verified no artwork Save occurred. Retrying this same product and numbered JPG.')
        value.setdefault('history',[]).append(dict(at=prep.now(),event='untouched_browser_upload_restarted'))
        save(cur,key,value)
        return value


def recover_selected_empty_editors(user,*,page_supported=False,processing_supported=False):
    """Recover this known pre-permit handoff bug, never uncertain supplier writes.

    Called only by companions advertising the empty-editor transition fix.
    resume_unstarted independently checks fresh source, empty assets and the full
    pinned supplier business state before removing an unused upload intent.
    """
    prep.require_user(user)
    from companion_poll_transaction import connection
    with connection(prep.connect) as conn,conn.cursor() as cur:
        cur.execute("""SELECT key,value->'browser'->>'token_hash' AS claim FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND (value->>'status'='Needs review' OR (%s AND value->>'status'='Browser uploading'
                 AND (value->'browser'->>'claimed_at')::timestamptz<now()-interval '90 seconds'))
            AND value->'browser'->>'started'='false'
            AND COALESCE(value->'signin_wait'->>'state','')<>'waiting'
            AND ((value->'browser'->>'last_stage'='page'
                  AND value->'browser'->>'client_error'='An existing editor requires manual review.'
                  AND value->'product_browser'->>'verified'='true')
              OR (value->'browser'->>'last_stage' IN ('signin','readiness')
                  AND value->'browser'->>'client_error' IN ('Sign into Prodigi in Edge, then review the same draft.',
                    'The exact Prodigi order page did not become ready; check its loading or sign-in state.')
                  AND (COALESCE((value->>'readiness_recoveries')::int,0)<1
                    OR (%s AND COALESCE(value->>'readiness_recovery_policy','')<>'fresh-owned-context-v1'))
                  AND (value->'product_browser'->>'verified'='true' OR value ? 'reset_authorisation'))
              OR (%s AND value->>'status'='Browser uploading'
                  AND (value->'product_browser'->>'verified'='true' OR value ? 'reset_authorisation')
                  AND (COALESCE(value->>'readiness_recovery_policy','')<>'fresh-owned-context-v1'
                    OR COALESCE((value->>'unacknowledged_handoff_recoveries')::int,0)<=3))
              OR (%s AND value->'browser'->>'last_stage'='permit'
                  AND value->>'message' LIKE 'Prodigi returned HTTP 429;%%'
                  AND COALESCE((value->>'api_rate_recoveries')::int,0)<1
                  AND COALESCE((value->>'api_rate_retry_at')::timestamptz,'epoch')<now()
                  AND (value->'product_browser'->>'verified'='true' OR value ? 'reset_authorisation'))
              OR value->'browser'->>'lease_required'='true'
              OR (%s AND value->'browser'->>'last_stage'='uploaded'
                  AND value->'browser'->>'client_error'='The expected Prodigi control did not finish loading.'
                  AND COALESCE((value->>'processing_recoveries')::int,0)<1
                  AND (value->'product_browser'->>'verified'='true' OR value ? 'reset_authorisation')))
            AND NOT value ? 'submission'
            AND COALESCE(value->'last_failure'->>'code','') NOT IN ('execution.artwork.RetryExhausted','execution.artwork.ChangedDraft')
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            ORDER BY updated_at LIMIT 2""",(page_supported,page_supported,page_supported,page_supported,processing_supported))
        keys=[(row['key'],row.get('claim')) for row in cur.fetchall()]
    recovered=recover_saved_uploads(user)
    for key,claim in keys:
        try:
            recovered+=bool(_recover_ready_editor(user,key,page_supported=page_supported,processing_supported=processing_supported))
        except (ValueError,PermissionError):
            from orders_execution import hold_changed
            recovered+=bool(hold_changed(key,claim,'artwork'))
    if recovered:
        import logging
        logging.getLogger(__name__).info('ORDERS_EMPTY_EDITOR_RECOVERY resumed=%d',recovered)
    return recovered


def saved_readback_candidate(value):
    """Backed-off read-only reconciliation; never grants another Save permit."""
    receipt=value.get('browser') or {}
    expired_save=bool(value.get('message')==EXPIRED_SAVE_MESSAGE
        and receipt.get('lease_required') is True and receipt.get('token_hash')
        and not receipt.get('verified') and not value.get('last_failure'))
    if (value.get('status')!='Needs review' or receipt.get('started') is not True or receipt.get('verified')
            or (receipt.get('last_stage') not in ('save','readback') and not expired_save)
            or value.get('submission') or value.get('hidden')):return False
    for retry_at in (value.get('saved_readback_retry_at'),value.get('api_rate_retry_at')):
        if retry_at:
            try:
                if datetime.fromisoformat(retry_at)>datetime.now(timezone.utc):return False
            except (TypeError,ValueError):return False
    if expired_save:return True
    # An in-flight worker from before a rolling deploy may record the old
    # validation stop on either the initial Save or its first readback.
    if (held_save_receipt(value) and receipt.get('last_stage') in ('save','readback')
            and value.get('message','').startswith('Unrecognised supplier validation format (validationfailed items 0 assets value missingrequiredassets word16,')):
        return True
    if receipt.get('client_error')=='The expected Prodigi control did not finish loading.':return True
    # A failed GET or not-yet-visible original does not prove Save failed.
    # Re-enter verification only: _finish still checks the entire source,
    # draft, placement, asset identity and bytes; no Save permit is issued.
    failure=value.get('last_failure') or {}
    # Older retained-original readback incorrectly required sizeBytes in the
    # asset GET response. Resume only its exact metadata stop with the original
    # pre-Save identity and matching source/companion byte-verification proof.
    # _finish independently checks fresh metadata and the full original again.
    import re
    from prodigi_retained_original import UUID
    sha=(value.get('snapshot') or {}).get('output',{}).get('sha256')
    if (not receipt.get('client_error') and receipt.get('retained_original_required') is True
            and isinstance(receipt.get('retained_asset_id'),str) and re.fullmatch(UUID,receipt['retained_asset_id'])
            and isinstance(sha,str) and re.fullmatch(r'[a-f0-9]{64}',sha)
            and receipt.get('retained_original_sha256')==sha==receipt.get('companion_sha256')
            and failure.get('error_type')=='ValueError' and failure.get('stage') in ('artwork.save','artwork.readback')
            and failure.get('message') in tuple(message+' Browser stage: '
                +failure['stage'].removeprefix('artwork.')+'.' for message in (
                    'Supplier original-file metadata differs from the archived JPG.',
                    'Changed sibling artwork has not passed its own Save verification.',
                    'Changed sibling product has not passed its own selection verification.'))):
        return True
    # One read-only migration check for a legacy verifier that hashed a supplier
    # transform as though it were the original. A new-policy checksum failure
    # remains a hard stop; it never authorises another Save.
    if (not receipt.get('client_error') and receipt.get('original_binding_policy')!=ORIGINAL_BINDING_POLICY
            and failure.get('stage')=='artwork.readback' and failure.get('error_type')=='ValueError'
            and failure.get('message')=='Supplier artwork does not match the exact archived numbered JPG. Browser stage: readback.'):
        return True
    if (not receipt.get('client_error') and failure.get('stage') in ('artwork.save','artwork.readback')
            and (failure.get('error_type')=='ReadUnavailable' or failure.get('message') in (
                'The print image could not be bound to one original uploaded asset. Browser stage: save.',
                'The print image could not be bound to one original uploaded asset. Browser stage: readback.'))):
        return True
    paths=receipt.get('readback_changed_fields')
    return bool(isinstance(paths,list) and paths and all(isinstance(path,str) and
        re.fullmatch(r'items\[\d+\]\.(?:unitPrice|lineTotal|assets|sizing|sku|catalogueVariantId|catalogueProductId|attributes|name|productName)(?:[.\[].*)?',path) for path in paths))


def missing_save_candidate(value):
    receipt=value.get('browser') or {};previous=value.get('missing_save_recovery') or {}
    eligible=bool(value.get('status')=='Needs review' and receipt.get('started') is True
        and receipt.get('last_stage') in ('save','readback') and not receipt.get('verified')
        and not receipt.get('client_error') and not value.get('submission') and not value.get('write_intent')
        and not value.get('hidden') and previous.get('attempts',0)<1
        and value.get('message','').startswith('Browser upload is not confirmed. No automatic retry will occur.'))
    if not eligible:return False
    try:
        stamp=datetime.now(timezone.utc)
        return ((stamp-datetime.fromisoformat(receipt['save_permitted_at'])).total_seconds()>=60
            and (not previous.get('next_check_at') or datetime.fromisoformat(previous['next_check_at'])<=stamp))
    except (KeyError,ValueError,TypeError):return False


@stages.stale_result(False)
def recover_missing_save(key):
    """Two stable empty reads and verified library bytes precede a new permit."""
    provider,resolver,_,sandbox=context(key)
    if sandbox:return False
    with stages.edit(LOCK) as q:
        value=read(q,key)
        if not missing_save_candidate(value):return False
        receipt=value['browser'];stamp=datetime.now(timezone.utc)
        try:age=(stamp-datetime.fromisoformat(receipt['save_permitted_at'])).total_seconds()
        except (KeyError,TypeError,ValueError):return False
        if age<60:return False
        from inbox_companion import submission_guard
        submission_guard(value)
        snap,order,item=checked(value,provider,resolver,False)
        # Use the same post-Save quote comparison as independent artwork
        # readback. A completely omitted optional quote pair cannot strand a
        # proved empty draft. The observations below still hash the full actual
        # response, requiring two identical reads before retiring the old token.
        before,_,_=verified_sibling_progress(q,value,order,item['id'],provider,resolver)
        comparable_business=business(order,item['id'],after_save=True,before=before)
        original_business=business(before,item['id'],after_save=True)
        from prodigi_reset import consumed_reset_empty_recovery
        reset_empty=consumed_reset_empty_recovery(value,receipt,order,item)
        if (has_existing_artwork(item) or (not reset_empty and has_existing_artwork({'assets':receipt.get('empty_slots',[])}))
            or (not reset_empty and bool(item.get('assets')) and item['assets']!=receipt.get('empty_slots',[]))
            or comparable_business!=original_business
            or receipt.get('companion_sha256')!=snap['output']['sha256']):return False
        previous=value.get('missing_save_recovery') or {}
        observed=dict(business_hash=prep.digest(business(order,item['id'])),
            slots_hash=prep.digest(item.get('assets') or []),source_sha256=snap['output']['sha256'])
        if any(previous.get(k)!=v for k,v in observed.items()):
            value['missing_save_recovery']=dict(**observed,observed_at=prep.now(),attempts=0,
                next_check_at=(stamp+timedelta(seconds=30)).isoformat())
            save(q,key,value);return False
        try:elapsed=(stamp-datetime.fromisoformat(previous['observed_at'])).total_seconds()
        except (KeyError,ValueError,TypeError):return False
        if elapsed<30:return False
        from prodigi_upload_recovery import reusable_asset
        value['missing_save_recovery']['next_check_at']=(stamp+timedelta(seconds=60)).isoformat()
        save(q,key,value)
        try:asset_id=reusable_asset(provider,receipt['filename'],snap)
        except Exception:
            import logging
            logging.getLogger(__name__).warning('ORDERS_MISSING_SAVE_LIBRARY deferred key=%s',key)
            return False
        # The previous Save is not replayed. Its token is retired atomically.
        # A fresh handoff rechecks this exact empty item before one new Save.
        value['browser_history']=(value.get('browser_history',[])+[dict(
            claimed_at=receipt.get('claimed_at'),filename=receipt['filename'],started=True,
            last_stage='save',recovery='confirmed_empty_after_save')])[-8:]
        value['missing_save_recovery']={**previous,'attempts':1,'recovered_at':prep.now()}
        value['upload_recovery']=dict(attempts=1,retry_at=prep.now(),
            source_sha256=snap['output']['sha256'],filename=receipt['filename'],asset_id=asset_id,
            before=deepcopy(business(order,item['id'])),empty_slots=deepcopy(item.get('assets') or []))
        if reset_empty:
            # Both raw supplier reads proved the authorised replacement left
            # this exact item empty. Preserve its consumed authorisation, then
            # re-arm only the same generation/source. Reuse a verified library
            # file, or upload the identical pinned JPG if it never persisted.
            proof=value['reset_authorisation']
            value['reset_authorisation_history']=(value.get('reset_authorisation_history',[])+[deepcopy(proof)])[-20:]
            proof.pop('used_at')
            proof.update(before=deepcopy(business(order,item['id'])),assets=deepcopy(item.get('assets') or []),
                recovery_policy='confirmed-empty-reset-save-v1',rearmed_at=prep.now(),
                previous_save_permitted_at=receipt['save_permitted_at'])
        value.pop('browser');value.pop('last_failure',None)
        value.update(status=WAITING,message='Two independent reads confirmed the unchanged empty item. '+
            ('Reusing the checksum-verified JPG' if asset_id else 'Uploading the same checksum-pinned JPG under a new filename')+' with a fresh Save permit.')
        save(q,key,value);return True


def recover_saved_uploads(user):
    """Re-read uncertain Saves before any bounded, independently proved recovery."""
    prep.require_user(user)
    from companion_poll_transaction import connection
    with connection(prep.connect) as conn,conn.cursor() as cur:
        cur.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status'='Needs review' AND value->'browser'->>'started'='true'
          AND (value->'browser'->>'last_stage' IN ('save','readback') OR value->>'message'=%s)
          AND NOT value ? 'submission' AND NOT COALESCE((value->>'hidden')::boolean,false)
          ORDER BY updated_at LIMIT 20""",(EXPIRED_SAVE_MESSAGE,))
        rows=cur.fetchall()
        keys=[row['key'] for row in rows if saved_readback_candidate(row['value'])][:2]
        missing=[row['key'] for row in rows if missing_save_candidate(row['value'])][:2]
    recovered=0
    for key in keys:
        def receipt(q):
            value=read(q,key);b=value.get('browser') or {}
            if not saved_readback_candidate(value):
                raise PermissionError('Saved artwork recovery is unavailable.')
            attempts=value.get('saved_readback_recoveries',0)+1
            value['saved_readback_recoveries']=attempts
            value['saved_readback_retry_at']=(datetime.now(timezone.utc)+timedelta(seconds=min(900,30*2**min(attempts-1,5)))).isoformat()
            return value
        try:
            result=_finish(key,receipt,'readback')
            recovered+=result.get('status') not in ('Needs review','Handoff unavailable')
        except Exception:
            # One unavailable source must not starve the second due readback.
            import logging
            logging.getLogger(__name__).warning('ORDERS_SAVED_READBACK deferred key=%s',key)
    for key in missing:
        def receipt(q):
            value=read(q,key)
            if not missing_save_candidate(value):
                raise PermissionError('Missing artwork recovery is unavailable.')
            return value
        # A delayed supplier attachment must be verified, never overwritten.
        try:
            result=_finish(key,receipt,'readback')
            if result.get('status') not in ('Needs review','Handoff unavailable'):
                recovered+=1
                continue
            recovered+=bool(recover_missing_save(key))
        except (ValueError,PermissionError):pass
        except Exception:
            import logging
            logging.getLogger(__name__).warning('ORDERS_MISSING_SAVE_RECOVERY deferred key=%s',key)
    return recovered


@stages.stale_result(False)
def _recover_ready_editor(user,key,*,page_supported=False,processing_supported=False):
    provider,resolver,_,sandbox=context(key)
    resolver=stages.resolver_once(resolver)
    with stages.edit(LOCK) as q:
        value=read(q,key);receipt=value.get('browser') or {}
        if page_supported and not sandbox:
            from prodigi_upload_recovery import retire_expired_handoff
            if retire_expired_handoff(q,value,provider,resolver):
                save(q,key,value);return True
        if (value.get('signin_wait') or {}).get('state')=='waiting':return False
        if (value.get('last_failure') or {}).get('code')=='execution.artwork.RetryExhausted':return False
        stalled=False;unacknowledged=False
        if page_supported and (value.get('status')=='Browser uploading' or
                (receipt.get('lease_required') and value.get('status')=='Needs review')):
            try:
                stamp=datetime.now(timezone.utc)
                claimed=datetime.fromisoformat(receipt['claimed_at'])
                age=(stamp-claimed).total_seconds()
                if receipt.get('lease_required'):
                    from orders_execution import read as execution_read,alive
                    lease=execution_read(q,value,'artwork')
                    if alive(value,lease,'artwork'):return False
                    # Diagnostic telemetry cannot expire an acknowledged lease.
                    # Only its authoritative deadline can retire an unused plan.
                    unacknowledged=age>90
                    stalled=unacknowledged
                else:
                    q.execute('SELECT key,value FROM app_settings WHERE key=%s',('orders_runtime:'+str(value['allocation_id']),))
                    seen=q.fetchone();seen=seen['value'] if seen else {}
                    last_seen=datetime.fromisoformat(seen['seen_at']) if seen else None
                    stale=last_seen is None or (stamp-last_seen).total_seconds()>90
                    unacknowledged=age>300 and stale and (not seen or
                        (seen.get('claim')!=receipt.get('token_hash') and last_seen<claimed))
                    stalled=unacknowledged or (age>300 and stale and seen.get('claim')==receipt.get('token_hash')
                        and value.get('readiness_recovery_policy')!=READINESS_POLICY)
            except (KeyError,TypeError,ValueError):pass
        if ((value.get('status')!='Needs review' and not stalled) or receipt.get('started') is not False
            or any(value.get(k) for k in ('submission','write_intent','document_write_intent','hidden'))):return False
        fit_timeout=(receipt.get('last_stage')=='orientation' and not receipt.get('save_permitted_at')
                     and receipt.get('client_error')=='The expected Prodigi control did not finish loading.'
                     and value.get('api_attachment_recoveries',0)==0)
        if page_supported and (stalled or fit_timeout or receipt.get('client_error') in (
                'The supplier browser response was interrupted. Verify the saved order before continuing.',
                'The uploaded image did not become available in the Prodigi picker.',
                'Prodigi image selection did not finish after the verified library image became ready.')):
            from prodigi_api_artwork import recover_unused_fallback
            if recover_unused_fallback(value,provider,resolver):
                save(q,key,value);return True
        rate_wait=(page_supported and receipt.get('last_stage')=='permit'
                   and value.get('message','').startswith('Prodigi returned HTTP 429;')
                   and value.get('api_rate_recoveries',0)<1)
        processing_wait=(processing_supported and receipt.get('last_stage')=='uploaded'
                         and receipt.get('client_error')=='The expected Prodigi control did not finish loading.'
                         and value.get('processing_recoveries',0)<1)
        readiness=stalled or receipt.get('last_stage') in ('signin','readiness') and receipt.get('client_error') in (
            'Sign into Prodigi in Edge, then review the same draft.',
            'The exact Prodigi order page did not become ready; check its loading or sign-in state.')
        if readiness:
            attempts=value.get('readiness_recoveries',0)
            if page_supported and value.get('readiness_recovery_policy')!=READINESS_POLICY:attempts=0
            if attempts>=1 and not unacknowledged:return False
            _,order,item=checked(value,provider,resolver,sandbox)
            from prodigi_reset import replacement_allowed
            if not ((value.get('product_browser') or {}).get('verified') is True or replacement_allowed(value,order,item)):return False
        elif rate_wait or processing_wait:
            if value.get('api_rate_retry_at') and datetime.fromisoformat(value['api_rate_retry_at'])>datetime.now(timezone.utc):return False
            _,order,item=checked(value,provider,resolver,sandbox)
            from prodigi_reset import replacement_allowed
            if not ((value.get('product_browser') or {}).get('verified') is True or replacement_allowed(value,order,item)):return False
        elif not (receipt.get('last_stage')=='page' and receipt.get('client_error')=='An existing editor requires manual review.'
                  and (value.get('product_browser') or {}).get('verified') is True):return False
        # Nested stage would lose the outer observation. Perform its exact checks here.
        _,order,item=checked(value,provider,resolver,sandbox)
        if (has_existing_artwork(item) or (item.get('assets') or [])!=receipt.get('empty_slots',[])
            or business(order,item['id'])!=receipt.get('before')):return False
        if unacknowledged and value.get('unacknowledged_handoff_recoveries',0)>=3:
            value.update(status='Needs review',message='The companion did not acknowledge three replacement handoffs. This item has yielded the queue; check the desktop connection.')
            prep.record_failure(value,'execution.artwork',value['message'],'RetryExhausted')
            save(q,key,value)
            return True
        from prodigi_upload_recovery import clear_deferred_retry
        clear_deferred_retry(value)
        value.setdefault('browser_history',[]).append({k:receipt.get(k) for k in ('claimed_at','filename','started','last_stage')})
        if rate_wait:value['api_rate_recoveries']=value.get('api_rate_recoveries',0)+1
        if processing_wait:value['processing_recoveries']=value.get('processing_recoveries',0)+1
        if readiness:
            if unacknowledged:
                value['unacknowledged_handoff_recoveries']=value.get('unacknowledged_handoff_recoveries',0)+1
            else:
                value['readiness_recoveries']=attempts+1
                if page_supported:value['readiness_recovery_policy']=READINESS_POLICY
        value.pop('browser',None);value.pop('last_failure',None)
        value.update(status=WAITING,message='Retrying the unchanged empty item in a fresh companion page; no Save was repeated.')
        save(q,key,value)
        return True


@stages.stale_result({'status':'Handoff unavailable'})
def _finish(key,read_receipt,stage,client_error='',client_error_code=''):
    provider,resolver,_,sandbox=context(key)
    with stages.edit(LOCK) as cur:
        try:
            value=read_receipt(cur)
        except (ValueError,PermissionError):
            # A removed/superseded receipt must not wedge the desktop queue.
            # This performs no supplier read/write and never grants Save.
            return {'status':'Handoff unavailable'}
        value['browser']['last_stage']=stage
        if client_error:value['browser']['client_error']=str(client_error)[:240]
        if client_error_code:value['browser']['client_error_code']=client_error_code
        if value['browser'].get('verified'):
            return {'status':value['status']}
        value.pop('upload_retry_pending',None)
        try:
            snap,order,item=checked(value,provider,resolver,sandbox,readback=True)
            # Saving the first artwork makes Prodigi calculate target-item prices.
            # Pre-Save checks stay strict; charges and every other item stay pinned.
            before=value['browser']['before']
            if not sandbox:
                # A sibling can select its mapped product after this Save began.
                # Require its independent blank-to-product proof, then its saved
                # original bytes. This advances a comparison, never a Save permit.
                before,verified,selected=verified_sibling_progress(cur,value,order,item['id'],provider,resolver)
                if selected:value['browser']['verified_selected_sibling_items']=selected
                if verified:value['browser']['verified_sibling_items']=verified
            current_business=business(order,item['id'],after_save=True,before=before)
            expected_business=business(before,item['id'],after_save=True)
            if not value['browser']['started'] or current_business!=expected_business:
                from prodigi_product_browser import changed_fields
                value['browser']['readback_changed_fields']=changed_fields(expected_business,current_business)
                value['browser']['readback_price_differences']=price_differences(before,order)
                from orders_execution_errors import transient_artwork_ack, AcknowledgementUnavailable
                ack_wait=transient_artwork_ack(value['browser'])
                page_wait=(stage in ('open','readiness') and client_error in (
                    'The woken order page did not expose its identity.',
                    'The exact Prodigi order page did not become ready; check its loading or sign-in state.',
                    'The supplier browser response was interrupted. Verify the saved order before continuing.',
                    'The supplier order tab closed. Verify its saved state before continuing.'))
                upload_wait=(stage=='uploaded' and client_error in (
                    'Prodigi image upload did not finish within the allowed time.',
                    'Prodigi image library stayed busy after the uploaded image became available.',
                    'Prodigi image selection did not finish after the verified library image became ready.',
                    'The uploaded image did not become available in the Prodigi picker.',
                    'The expected Prodigi control did not finish loading.',
                    'Prodigi image processing stopped responding before Save.',
                    'The supplier browser response was interrupted. Verify the saved order before continuing.',
                    'The supplier order tab closed. Verify its saved state before continuing.'))
                if (value['browser']['started'] is False and (page_wait or upload_wait or ack_wait)
                        and business(order,item['id'])==before
                        and not has_existing_artwork(item)
                        and (item.get('assets') or [])==value['browser'].get('empty_slots',[])):
                    value['upload_retry_pending']=True
                    if ack_wait:
                        raise AcknowledgementUnavailable('Companion execution acknowledgement is temporarily unavailable. '
                            'The saved draft is unchanged; safe recovery is pending.')
                    reason='page stopped responding' if page_wait else 'upload or image selection did not complete'
                    raise ValueError('The supplier '+reason+' before artwork Save. The saved draft is unchanged; safe recovery is pending.')
                raise ValueError('Supplier order changed or Save was not permitted. Review this exact draft.')
            value['browser'].pop('readback_changed_fields',None)
            if value['browser'].get('companion_sha256')!=snap['output']['sha256']:
                raise ValueError('The paired companion source checksum was not confirmed.')
            assets=item.get('assets') or []
            if len(assets)!=1 or assets[0].get('printArea')!='default' or not has_existing_artwork(item):
                raise ValueError('Browser upload is not confirmed. No automatic retry will occur.')
            value['browser']['original_binding_policy']=ORIGINAL_BINDING_POLICY
            asset_id,raw_verified=verify_original(provider,original_file(assets[0]['url'],snap['dimensions']),
                value['browser']['filename'],snap['output'],snap['dimensions'],
                **({'asset_id':value['browser']['retained_asset_id']} if value['browser'].get('retained_asset_id') else {}))
            # A second read catches concurrent edits during the byte download.
            _,latest,current=checked(value,provider,resolver,sandbox,readback=True)
            if latest!=order:
                # Download status may progress independently; artwork and business must not change.
                if (business(latest,item['id'],after_save=True)!=business(order,item['id'],after_save=True) or
                    [a.get('url') for a in current.get('assets',[])]!=[assets[0]['url']]):
                    raise ValueError('Supplier artwork/order changed during verification.')
            from prodigi_qa import evaluate
            url_hash=prep.digest(assets[0]['url']); qa=evaluate(snap,latest,current,url_hash)
            qa.update(companion_source_sha256_verified=True,supplier_original_bytes_verified=raw_verified,
                supplier_asset_identity_verified=True,supplier_full_image_fit_verified=True)
            value.update(write_intent=True,url_hash=url_hash,checks=qa['checks'],qa=qa,
                status='Ready for manual payment' if all(qa['checks'].values()) else 'Needs QA',
                message='Companion verified the numbered JPG checksum; supplier product, uploaded asset and full-image fit verified. '+
                    ('Payment and production remain manual.' if not qa['blockers'] else ' '.join(qa['blockers'])))
            value['browser']['readback_price_differences']=price_differences(before,order)
            value['browser'].update(verified=True,verified_at=prep.now(),
                original_sha256=snap['output']['sha256'],original_asset_id=asset_id,
                supplier_original_bytes_verified=raw_verified,full_image_fit_verified=True)
            if value['browser'].get('api_original_fallback'):
                from prodigi_api_artwork import FALLBACK_POLICY
                receipt=value['api_artwork']
                if (receipt.get('browser_fallback',{}).get('policy')!=FALLBACK_POLICY
                        or asset_id!=receipt.get('asset_id') or not raw_verified):
                    raise ValueError('Browser attachment differs from the verified API original.')
                receipt.update(phase='verified',verified_at=prep.now())
                value['browser']['api_artwork']=True
            value.pop('last_failure',None)
            from prodigi_full_qa import enabled,live_enabled
            if not sandbox and latest.get('issues'):
                value.update(status='Needs review',message='Numbered artwork and fit verified. Prodigi still reports missing artwork. Keep paused and recheck supplier issues before final QA. Do not upload again.')
            elif enabled() and (sandbox or live_enabled()):
                if sandbox:
                    value.update(status='Checking QA',message='Artwork saved. Checking production evidence, certificate and packing slip.')
                else:
                    from prodigi_dashboard_qa import enqueue
                    enqueue(value,provider,resolver,lambda _:None,verified_order=latest)
            if sandbox:
                value.update(sandbox_unpaid_verified=True,artwork_readback_verified=True)
        except Exception as error:
            value.update(status='Needs review',message=str(error) if isinstance(error,ValueError)
                else 'Supplier artwork could not be verified. Review the exact draft; no automatic retry.')
            retry_after=getattr(error,'retry_after',None)
            if isinstance(retry_after,(int,float)) and 0<=retry_after<86400:
                value['api_rate_retry_at']=(datetime.now(timezone.utc)+timedelta(seconds=max(5,retry_after))).isoformat()
            if stage=='save' and not sandbox and not value.get('submission'):
                from prodigi_status_sync import recent_held_save
                if recent_held_save(value):
                    # An earlier empty-slot poll may still have a long backoff.
                    value.setdefault('supplier_sync',{})['next_at']=prep.now()
            value['message']+=' Browser stage: '+stage+'.'
            if client_error:value['message']+=' '+str(client_error)[:240]
            from orders_execution_errors import AcknowledgementUnavailable
            prep.record_failure(value,'execution.artwork' if isinstance(error,AcknowledgementUnavailable)
                else 'artwork.'+stage,value['message'],type(error).__name__)
        save(cur,key,value)
    return {'status':value['status']}
