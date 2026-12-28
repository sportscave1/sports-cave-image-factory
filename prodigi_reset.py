"""Owner-requested full reset of an existing unpaid draft, without deleting it.

Old receipts are archived, tokens retired, and one exact artwork replacement is
authorised. The supplier keeps its existing image until the browser saves the
replacement. A committed/uncertain Save must be reconciled before reset.
"""
from copy import deepcopy
import json
import uuid
import prodigi_preparation as prep
import prodigi_browser as browser

RETRY_MESSAGES=(
    'The exact reset draft changed; review it before clearing its editor.',
    'Existing supplier artwork requires an explicit full Reset.',
    'Changed sibling artwork has not passed its own Save verification.',
    'Changed sibling product has not passed its own selection verification.',
)


def reset_order(user,allocation_id,*,expected_export=None):
    prep.require_user(user)
    if not prep.enabled():raise ValueError('Orders preparation is paused.')
    aid=int(allocation_id)
    old=prep.read(aid)
    if expected_export and (not old or old!=expected_export[0] or old.get('status')!='Needs review'
            or (old.get('product_browser') and old['product_browser'].get('verified') is not True)):
        raise ValueError('The failed export changed before replacement.')
    if old and old.get('unit_split'):
        from prodigi_consolidation import read_job
        with prep.connect() as c,c.cursor() as q:split=read_job(q,old['unit_split'])
        if split.get('phase')!='Complete':
            raise ValueError('Numbered supplier items are being separated. Reconcile that operation before Reset.')
    if old and old.get('merge_pending'):
        raise ValueError('This order is being consolidated. Review its merge receipt before any Reset; the original supplier order has been preserved.')
    if not old:return prep.request(user,aid)
    if old.get('api_artwork') and old['api_artwork'].get('phase')!='verified':
        raise ValueError('The API artwork operation must reconcile before Reset; its original order and checkpoint are retained.')
    if old.get('submission') or old.get('status') in ('Complete','Certificate pending','Submitted','Submitting','Submission uncertain'):
        raise ValueError('This order already has a submission intent. Reset cannot change submitted or production orders.')
    from inbox_companion import submission_guard
    submission_guard(old)
    receipt=old.get('browser') or {}
    temporary_proof=None
    if receipt.get('started') and not receipt.get('verified'):
        # Readback only. Do not revoke a Save that might still be in flight.
        if old.get('status')=='Browser uploading':raise ValueError('An artwork Save is in progress. Wait for its result before Reset.')
        browser.recheck(user,prep.PREFIX+str(aid))
        old=prep.read(aid)
        if not (old.get('browser') or {}).get('verified'):
            if browser.missing_save_candidate(old):
                browser.recover_missing_save(prep.PREFIX+str(aid))
                old=prep.read(aid)
                if old.get('upload_recovery') or (old.get('missing_save_recovery') or {}).get('observed_at'):
                    return old  # Same authorised recovery; never discard its consumed receipt.
            # A caller explicitly requested Reset. A saved temporary image whose
            # original has expired cannot pass original-byte verification. Keep
            # it unverified; authorise only replacement of this exact stable draft.
            from prodigi_retained_original import expired_temporary_upload
            provider,resolver,_,sandbox=browser.context(prep.PREFIX+str(aid))
            if not sandbox:
                snap,order,item=browser.checked(old,provider,resolver,False)
                temporary_proof=expired_temporary_upload(old,snap,order,item)
            if not temporary_proof:
                raise ValueError('The previous Save is uncertain. Its exact artwork must be verified before a full Reset.')
    product=old.get('product_browser') or {}
    if product.get('started') and not product.get('verified'):
        if old.get('status')=='Selecting product':raise ValueError('Product selection is in progress. Wait for its result before Reset.')
        from prodigi_product_browser import recheck
        recheck(user,prep.PREFIX+str(aid),allow_expired_blank=True);old=prep.read(aid)
        if old.get('product_browser') and not old['product_browser'].get('verified'):
            from prodigi_reset_product import retire_for_reset
            if retire_for_reset(user,prep.PREFIX+str(aid)):old=prep.read(aid)
        if old.get('product_browser') and not old['product_browser'].get('verified'):
            raise ValueError('The previous product selection is uncertain; it must be verified before Reset.')
    fresh,preparing=prep.preparation_snapshot(user,aid)
    if expected_export and (preparing or fresh.get('job_id')!=expected_export[1]):
        raise ValueError('The verified replacement export changed before Reset.')
    from prodigi_submission import LOCK as submission_lock
    with prep.connect() as c,c.cursor() as q:
        # Submission cannot reserve a new intent while reset is being committed.
        q.execute('SELECT pg_advisory_xact_lock(%s)',(submission_lock,))
        q.execute('SELECT pg_advisory_xact_lock(%s)',(prep.LOCK,))
        q.execute('SELECT pg_advisory_xact_lock(%s)',(browser.LOCK,))
        current=browser.read(q,prep.PREFIX+str(aid))
        if expected_export and current!=old:
            raise ValueError('The failed export changed during replacement.')
        if current.get('submission') or current.get('certificate_url'):
            raise ValueError('Submission or certificate completion started. Reset is blocked.')
        # A repeated click/HTTP retry returns the same newly queued generation.
        if current.get('reset_generation') and current['status'] in ('Queued','Preparing JPG','Awaiting browser upload','Awaiting product selection') and not current.get('browser'):
            return current
        if current.get('updated_at')!=old.get('updated_at'):
            raise ValueError('The worker advanced this order. Refresh its status before Reset.')
        oid,iid=current.get('order_id'),current.get('item_id')
        authorisation=None
        if oid or iid:
            if not oid or not iid:raise ValueError('The supplier item identity is incomplete; review it before Reset.')
            q.execute('SELECT 1 FROM app_settings WHERE key=%s',('prodigi_submit_order:'+oid,))
            if q.fetchone():raise ValueError('This supplier order already has a submission intent; Reset is blocked.')
            provider=prep.Client();order=provider.order(oid)
            # A pending JPG has no full mapping yet; the last verified source
            # still pins the existing item. Fresh mapping is rechecked on upload.
            snap=fresh if not preparing else current['snapshot']
            if order.get('status') in __import__('prodigi_submission').FINALISED:
                from prodigi_status_sync import observe_external
                observed=observe_external(q,current,order)
                if observed:return observed
            item=prep.validate_order(order,snap,oid,iid,allow_unselected=True,binding=current.get('consolidation_binding'))
            if order.get('charges') or order.get('shipments') or any(h.get('status') in ('in_production','partially_shipped','shipped','completed') for h in order.get('statusHistory') or []):
                raise ValueError('A charged or production order cannot be reset.')
            if expected_export:
                assets=item.get('assets') or []
                if (len(assets)!=1 or not current.get('url_hash')
                        or prep.digest(assets[0].get('url'))!=current['url_hash']):
                    raise ValueError('The saved artwork changed before automatic print replacement.')
            if temporary_proof and (temporary_proof['source_sha256']!=snap['output']['sha256']
                    or temporary_proof['assets_hash']!=prep.digest(item.get('assets') or [])
                    or temporary_proof['business_hash']!=prep.digest(browser.business(order,iid))):
                raise ValueError('The temporary supplier image or draft changed before its requested replacement.')
            authorisation=dict(order_id=oid,item_id=iid,before=browser.business(order,iid),assets=deepcopy(item.get('assets') or []))
            if temporary_proof:authorisation['replacement_basis']=temporary_proof
        generation=str(uuid.uuid4())
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())',
            ('prodigi_reset_history:'+str(aid)+':'+generation,json.dumps(current)))
        value=dict(allocation_id=aid,order_id=oid or '',item_id=iid or '',snapshot=fresh,fingerprint=prep.digest(fresh),
            requester=str(user['id']),browser_requested=True,checks={},status='Preparing JPG' if preparing else 'Queued',
            message='Reset queued. Starting product verification, artwork upload and all QA again.',
            reset_generation=generation,history=current.get('history',[])[-20:]+[dict(at=prep.now(),event='full_reset',actor=str(user['id']),generation=generation)])
        if authorisation:value['reset_authorisation']=dict(**authorisation,generation=generation)
        for field in ('unit_split','consolidation_binding'):
            if field in current:value[field]=deepcopy(current[field])
        # Retire a grouped QA token on siblings too. A late finish cannot restore
        # an old result over this reset, and all items must pass the next batch.
        if oid:
            q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s",(oid,))
            for row in q.fetchall():
                sibling=row['value']
                if sibling['allocation_id']==aid or sibling.get('submission'):continue
                previous=sibling.pop('dashboard_qa',None)
                if previous:
                    sibling.setdefault('dashboard_qa_history',[]).append({k:previous.get(k) for k in ('policy','checked_at','claimed_at','verified')})
                    sibling['checks']={}
                    if (sibling.get('browser') or {}).get('verified'):
                        sibling.update(status='Checking QA',message='Waiting for the reset sibling before fresh whole-order QA.')
                    prep.save(q,sibling)
        prep.save(q,value)
        q.execute("UPDATE app_settings SET value=value || %s::jsonb,updated_at=now() WHERE key=%s",
            (json.dumps(dict(active=False,resolved_at=prep.now())),prep.FAILURE_PREFIX+str(aid)))
        return value


def authorisation_scope(value,order,item):
    proof=value.get('reset_authorisation') or {}
    return bool(proof and proof.get('generation')==value.get('reset_generation') and not proof.get('used_at')
        and proof.get('order_id')==str(order.get('id')) and proof.get('item_id')==str(item.get('id'))
        and proof.get('assets')==(item.get('assets') or []))


def replacement_allowed(value,order,item):
    return authorisation_scope(value,order,item) and value['reset_authorisation'].get('before')==browser.business(order,item['id'])


def consumed_reset_empty_recovery(value,receipt,order,item):
    """Identify the exact consumed owner Reset; never authorise a supplier write."""
    proof=value.get('reset_authorisation') or {}
    return bool(proof.get('generation') and proof.get('generation')==value.get('reset_generation')
        and proof.get('used_at') and receipt.get('started') is True and not value.get('merge_pending')
        and proof.get('order_id')==str(order.get('id')) and proof.get('item_id')==str(item.get('id'))
        and proof.get('before')==receipt.get('before') and proof.get('assets')==receipt.get('empty_slots')
        and not browser.has_existing_artwork(item))


def same_reset_business(before,current):
    """Only valid calculated quote pairs can vary before a new upload claim."""
    left,right=deepcopy(before),deepcopy(current)
    old,new=left.get('items',[]),right.get('items',[])
    if len(old)>50 or len(new)>50:return False
    if [i.get('id') for i in old]!=[i.get('id') for i in new]:return False
    def quote_pair(item):
        keys=('unitPrice','lineTotal')
        if all(item.get(k) is None for k in keys):return ''
        # Reuse the bounded diagnostics' strict money validation. An absent
        # synthetic baseline makes both actual quote fields appear as changes.
        changes=browser.price_differences({'items':[{'id':item['id']}]},{'items':[item]})
        quotes=[d['after'] for d in changes]
        if len(quotes)!=2 or any(q['state']!='quoted' for q in quotes):return None
        return quotes[0]['currency'] if quotes[0]['currency']==quotes[1]['currency'] else None
    missing=object()
    for previous,latest in zip(old,new):
        if all(previous.get(k,missing)==latest.get(k,missing) for k in ('unitPrice','lineTotal')):continue
        a,b=quote_pair(previous),quote_pair(latest)
        if a is None or b is None or (a and b and a!=b):return False
        for entry in (previous,latest):
            for key in ('unitPrice','lineTotal'):entry.pop(key,None)
    return left==right


def advance_authorisation(cur,value,order,item,provider,resolver):
    """Refresh an unused owner Reset after independently verified sibling Saves.

    This creates no Save permit. Claim pins the entire fresh supplier response;
    permit still rejects any subsequent business, price or target-asset change.
    """
    if replacement_allowed(value,order,item):return
    if not authorisation_scope(value,order,item):return
    proof=value['reset_authorisation']
    from prodigi_units import verified_baseline
    separated,splits=verified_baseline(cur,value,proof['before'],order,resolver)
    selected,products=selected_sibling_baseline(cur,
        {**value,'reset_authorisation':{**proof,'before':separated}},order,item['id'],resolver)
    baseline,verified=browser.verified_sibling_baseline(cur,
        {'allocation_id':value['allocation_id'],'browser':{'before':selected}},
        order,item['id'],provider,resolver)
    current=browser.business(order,item['id'])
    if not same_reset_business(baseline,current):return
    value['reset_authorisation_history']=(value.get('reset_authorisation_history',[])+[deepcopy(proof)])[-20:]
    proof.update(before=current,refreshed_at=prep.now(),refresh_policy='verified-sibling-reset-v2',
        verified_siblings=verified,verified_selected_siblings=products,verified_unit_splits=splits)


def selected_sibling_baseline(cur,value,order,target,resolver,*,before=None,product_changes_only=False):
    """Adopt only a separately permitted blank-to-mapped product selection.

    Existing artwork still requires the independent Save/original-byte readback.
    No source, target or supplier operation is changed here.
    """
    before=deepcopy(value['reset_authorisation']['before'] if before is None else before);verified=[]
    fields=('sku','catalogueVariantId','catalogueProductId','attributes','name','productName')
    for previous in before.get('items',[]):
        iid=str(previous.get('id'))
        if iid==str(target):continue
        matches=[i for i in order.get('items',[]) if str(i.get('id'))==iid]
        if len(matches)!=1:continue
        current=matches[0]
        empty=not browser.has_existing_artwork(current)
        if (all(previous.get(k)==current.get(k) for k in fields)
                and (product_changes_only or not empty or previous.get('assets')==current.get('assets'))):continue
        cur.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'order_id'=%s AND value->>'item_id'=%s
            AND NOT COALESCE((value->>'hidden')::boolean,false) LIMIT 2""",(str(order['id']),iid))
        rows=cur.fetchall()
        if len(rows)!=1:raise ValueError('Changed sibling product has no unique verified selection.')
        sibling=rows[0]['value'];receipt=sibling.get('product_browser') or {}
        blank=receipt.get('blank_item') or {}
        if (receipt.get('started') is not True or receipt.get('verified') is not True
                or sibling.get('allocation_id')==value['allocation_id'] or blank.get('sku')
                or str(blank.get('id'))!=iid or browser.has_existing_artwork(blank)):
            raise ValueError('Changed sibling product has not passed its own selection verification.')
        original=browser.business({'items':[blank]},'')['items']
        if not same_reset_business({'items':[previous]},{'items':original}):
            raise ValueError('Changed sibling product has not passed its own selection verification.')
        snap=browser.snapshot(sibling,resolver,False)
        prep.validate_order(order,snap,sibling['order_id'],sibling['item_id'],binding=sibling.get('consolidation_binding'))
        if receipt.get('sku')!=current.get('sku'):
            raise ValueError('Changed sibling product differs from its verified selection.')
        for key in fields+(('assets','sizing') if empty else ()):
            if key in current:previous[key]=deepcopy(current[key])
            else:previous.pop(key,None)
        verified.append(iid)
    return before,verified
