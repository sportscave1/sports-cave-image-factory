"""Existing draft artwork only: no order creation, submission or payment.

Injected durable checkpoints precede every supplier mutation. An uncertain
response is reconciled against the same item and immutable original first.
"""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import re
import time
import uuid
from urllib.parse import urlsplit

import requests
import prodigi_preparation as prep
from prodigi_client import Client, ProdigiError, ReadUnavailable, identifier
from prodigi_retained_original import UUID

POLICY='existing-draft-original-v1'
QUALITY_POLICY='api-final-print-quality-v2'
QUALITY_EVIDENCE='Verified original'
FALLBACK_POLICY='verified-api-original-browser-attach-v1'
FALLBACK_WAITING='Awaiting API original attachment'


class ItemUpdateRejected(ProdigiError):
    """An explicit HTTP409 is a rejected PATCH, never a lost acknowledgement."""


def quality_matches(value,snap):
    import math
    receipt=value.get('api_artwork') or {};proof=receipt.get('quality') or {}
    ppi=proof.get('source_ppi');required=proof.get('required_ppi')
    physical=proof.get('physical_mm')
    return bool(receipt.get('phase')=='verified' and receipt.get('source_sha256')==snap['output']['sha256']
        and (value.get('browser') or {}).get('original_sha256')==snap['output']['sha256']
        and proof.get('policy')==QUALITY_POLICY and proof.get('print_ready') is True and not proof.get('blockers')
        and proof.get('job_id')==snap['job_id'] and proof.get('sha256')==snap['output']['sha256']
        and proof.get('sku')==snap['mapping']['prodigi_code'] and proof.get('dimensions')==snap['dimensions']
        and proof.get('number')==snap['number'] and proof.get('total')==snap['total']
        and proof.get('layout_pixel_proofs_verified') is True and proof.get('number_verified') is True
        and isinstance(ppi,list) and len(ppi)==2 and type(required) in (int,float) and math.isfinite(required) and required>=300
        and proof.get('resolution_basis')=='final-print-jpg'
        and all(type(n) in (int,float) and math.isfinite(n) and n>0 for n in ppi)
        and isinstance(physical,list) and len(physical)==2
        and all(type(mm) in (int,float) and math.isfinite(mm) and mm>0 for mm in physical)
        and all(pixels*25.4/mm>=required for pixels,mm in zip(snap['dimensions'],physical)))


def ensure_quality(value,snap,provider):
    if quality_matches(value,snap):return
    from prodigi_full_qa import approve_original
    # Preserve live browser production policy: resolution is measured on the
    # exact final JPG. Native source detail remains visible as an advisory.
    # The legacy strict native approval retains its default unchanged.
    proof=approve_original(snap,provider,require_native=False);proof['policy']=QUALITY_POLICY
    value['api_artwork']['quality']=proof
    if not quality_matches(value,snap):
        raise ValueError('API original print quality is not approved. '+' '.join(proof.get('blockers') or []))


class Adapter:
    """Small allowlist, separate from the legacy sandbox artwork gate."""
    def __init__(self, client=None):
        self.client=client or Client()

    def order(self, order_id):return self.client.order(order_id)
    def assets(self):return self.client.assets()
    def asset(self, asset_id):return self.client.asset(asset_id)

    def _write(self,path,body):
        method='POST' if path=='/assets:ingest' else 'PATCH'
        if not (path=='/assets:ingest' or re.fullmatch(r'/orders/[A-Za-z0-9-]{1,100}/items/[A-Za-z0-9-]{1,100}',path)):
            raise ValueError('Only artwork ingestion and an existing draft item are supported.')
        try:
            response=self.client.transport.request(method,'https://api.prodigi.com/v5'+path,
                headers={'X-API-Key':self.client.key,'Content-Type':'application/json'},
                json=body,timeout=(5,90),allow_redirects=False)
        except requests.RequestException:
            raise ReadUnavailable('Artwork acknowledgement uncertain; verifying the same saved operation.') from None
        if response.status_code not in (200,201):
            if method=='PATCH' and response.status_code==409:
                raise ItemUpdateRejected('Supplier artwork update rejected (HTTP 409).')
            error=ReadUnavailable('Supplier artwork request deferred.') if response.status_code in (429,500,502,503,504) else ProdigiError('Supplier artwork update rejected (HTTP '+str(response.status_code)+').')
            if response.status_code==429:
                from prodigi_client import read_retry_delay
                error.retry_after=read_retry_delay(response)
            raise error
        data=response.json().get('data')
        if not isinstance(data,dict):raise ReadUnavailable('Artwork response unavailable; verifying saved state.')
        return data

    def ingest(self,url,name):
        if urlsplit(url).scheme!='https':raise ValueError('HTTPS artwork is required.')
        return self._write('/assets:ingest',dict(url=url,name=name))

    def attach(self,order_id,item_id,asset_id):
        if not isinstance(asset_id,str) or not re.fullmatch(UUID,asset_id):raise ValueError('Canonical original asset required.')
        return self._write('/orders/'+identifier(order_id)+'/items/'+identifier(item_id),
            dict(sizing='fitPrintArea',assets=[dict(printArea='default',assetId=asset_id)]))


def invariant(order):
    from prodigi_browser import business
    result=business(order,'')
    for item in result['items']:
        item.pop('assets',None);item.pop('sizing',None)
    return result


def placements(order):
    return prep.digest([(i['id'],i.get('assets'),i.get('sizing')) for i in order['items']])


def unchanged(before,after):
    from prodigi_reset import same_reset_business
    return same_reset_business(invariant(before),invariant(after))


def guard(value,provider,resolver):
    from prodigi_browser import snapshot
    from inbox_companion import submission_guard
    if any(value.get(k) for k in ('submission','hidden','merge_pending','document_write_intent')):
        raise ValueError('This order cannot accept artwork preparation.')
    receipt=value.get('browser') or {}
    if value.get('write_intent') and not value.get('api_artwork'):
        raise ValueError('An existing artwork write must reconcile before API preparation.')
    if receipt and not receipt.get('api_artwork'):
        raise ValueError('An existing browser operation must finish before API artwork preparation.')
    submission_guard(value)
    snap=snapshot(value,resolver,False)
    order=provider.order(value['order_id'])
    # The Shopify importer uses the merchant pause window as well as drafts.
    # Use the same unpaid/editable/issue/history gate as admission and final QA;
    # a draft-only check strands otherwise authorised imported orders.
    item=prep.validate_order(order,snap,value['order_id'],value['item_id'],binding=value.get('consolidation_binding'))
    if order.get('charges') or order.get('shipments'):
        raise ValueError('Charged or shipped orders cannot accept artwork preparation.')
    if any(e.get('status') in ('in_production','partially_shipped','shipped','completed') for e in order.get('statusHistory') or []):
        raise ValueError('An order with production history cannot accept artwork preparation.')
    checkpoint=value.get('api_artwork') or {}
    if (checkpoint.get('empty_recovery_placements') and checkpoint.get('phase') in ('prepared','ingest_intent')
            and (placements(order)!=checkpoint['empty_recovery_placements']
                 or not unchanged(checkpoint['before'],order))):
        raise ValueError('The draft changed during empty original recovery.')
    return snap,order,item


def authorised(value,snap,order,item):
    from prodigi_browser import has_existing_artwork
    from prodigi_initial_artwork import require_current
    require_current(value,snap)
    if not has_existing_artwork(item):return
    proof=value.get('reset_authorisation') or {}
    if not proof:
        from prodigi_initial_artwork import current_permission,POLICY as INITIAL_POLICY
        history=value.get('history') or [];assets=item.get('assets') or []
        # The existing owner automation scope is per allocation, including a
        # separately identified line in a multi-item Shopify import. Adopt only
        # its first untouched admission; failures/old Saves cannot acquire it.
        first=(value.get('browser_requested') is True and current_permission(value,snap)
            and 1<=len(history)<=2 and history[0].get('event')=='requested'
            and history[0].get('actor')==value.get('requester')
            and all(e.get('event') in ('requested','existing_item_matched') for e in history)
            and not any(value.get(k) for k in ('browser','write_intent','dashboard_qa','reset_generation','upload_recovery','consolidation_binding'))
            and len(assets)==1 and assets[0].get('printArea')=='default'
            and isinstance(assets[0].get('url'),str) and assets[0]['url'].startswith('https://'))
        if first:
            from prodigi_browser import business
            generation=str(uuid.uuid4());value['reset_generation']=generation
            proof=dict(policy=INITIAL_POLICY,generation=generation,order_id=str(order['id']),item_id=str(item['id']),
                before=business(order,item['id']),assets=deepcopy(assets))
            value['reset_authorisation']=proof
    if not (proof.get('generation') and proof['generation']==value.get('reset_generation')
            and not proof.get('used_at') and proof.get('order_id')==str(order['id'])
            and proof.get('item_id')==str(item['id']) and proof.get('assets')==(item.get('assets') or [])
            and unchanged(proof.get('before') or {},order)):
        raise ValueError('Artwork replacement requires the unchanged owner-authorised draft.')


def verify_asset(provider,asset_id,snap):
    from prodigi_browser import verify_file
    row=provider.asset(asset_id)
    if row.get('status') in ('pending','uploading','processing'):
        raise ReadUnavailable('Supplier original processing is pending; the same asset will be checked again.')
    stream_dimensions=row.get('dimensions') is None
    if (row.get('id')!=asset_id or row.get('status')!='ready' or row.get('mimeType')!='image/jpeg'
            or not stream_dimensions and [(row.get('dimensions') or {}).get(k) for k in ('widthPx','heightPx')]!=snap['dimensions']
            or row.get('sizeBytes') is not None and row['sizeBytes']!=snap['output']['bytes']
            or not isinstance(row.get('url'),str)):
        raise ValueError('Retained API artwork does not match the exact archived numbered JPG.')
    output={**snap['output'],'expected_dimensions':snap['dimensions']} if stream_dimensions else snap['output']
    result=verify_file(row['url'],output)
    if result is False:raise ReadUnavailable('The retained original is not yet downloadable; the same asset will be rechecked.')
    if result is not True:raise ValueError('Retained original bytes were not verified.')
    return row


def verify_saved(provider,item,receipt,snap):
    from prodigi_browser import verify_file
    assets=item.get('assets') or []
    if len(assets)!=1 or assets[0].get('printArea')!='default':
        return False
    if receipt.get('browser_fallback',{}).get('policy')==FALLBACK_POLICY:
        from prodigi_browser import original_file,verify_original
        asset_id,verified=verify_original(provider,original_file(assets[0]['url'],snap['dimensions']),
            receipt['name'],snap['output'],snap['dimensions'],asset_id=receipt['asset_id'])
        return verified is True and asset_id==receipt['asset_id']
    if item.get('sizing')!='fitPrintArea':return False
    row=provider.asset(receipt['asset_id'])
    # GET exposes a download wrapper while assetId can resolve to a separately
    # signed storage link. Transport paths need not match: the canonical ID was
    # pinned and its full original verified before PATCH. Independently hash
    # the actual order URL against that same archived SHA, never a thumbnail.
    def identity(url):
        parsed=urlsplit(url or '')
        if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443):return None
        if not ((parsed.hostname or '').endswith('.blob.core.windows.net') or parsed.hostname=='live-services.pwinty.com'):return None
        return parsed.hostname,parsed.path
    expected=identity(row.get('url'));actual=identity(assets[0].get('url'))
    if not expected or not actual:return False
    if row.get('id')!=receipt['asset_id'] or row.get('status')!='ready':return False
    result=verify_file(assets[0]['url'],snap['output'])
    if result is False:raise ReadUnavailable('The saved original is not yet downloadable; readback remains queued.')
    if result is not True:
        raise ValueError('Saved API artwork checksum differs from the archived JPG.')
    return True


def confirmed_absent(receipt,kind,fingerprint,persist,value):
    """Two independent observations at least a minute apart, never a timeout."""
    previous=receipt.get(kind+'_absent') or {};stamp=datetime.now(timezone.utc)
    if previous.get('fingerprint')==fingerprint:
        try:
            if (stamp-datetime.fromisoformat(previous['at'])).total_seconds()>=60:
                receipt.pop(kind+'_absent',None)
                return True
        except (KeyError,ValueError,TypeError):pass
    else:
        receipt[kind+'_absent']=dict(fingerprint=fingerprint,at=stamp.isoformat())
        persist(value)
    return False


def stable_read(value,kind,read,persist):
    """Bound eventual-consistency reads without granting another supplier write."""
    receipt=value['api_artwork'];key=kind+'_read_mismatch'
    # An ingested JPEG may be marked ready before its original file endpoint
    # has any bytes. Only the first observation of this pinned pre-PATCH asset
    # gets a short retry window. Restarts resume the normal durable backoff.
    fresh=(kind=='original' and receipt.get('phase')=='ingest_intent'
           and receipt.get('asset_id') and receipt.get('attempts')==0 and key not in receipt)
    delays=iter((2,5) if fresh else ())
    while True:
        try:
            result=read()
            break
        except __import__('prodigi_browser').OriginalMismatch as error:
            details=error.read_diagnostics
        empty=(details.get('reason')=='declared_size' and details.get('http_status')==200
               and details.get('content_type')=='image/jpeg' and details.get('declared_bytes')==0
               and details.get('actual_bytes') is None and (details.get('expected_bytes') or 0)>0)
        observation=receipt.setdefault(key,dict(first_at=prep.now(),observations=0))
        observation['observations']+=1
        observation['last_read']=details
        receipt['readback_history']=(receipt.get('readback_history',[])+[
            dict(kind=kind,outcome='empty' if empty else 'mismatch',at=prep.now(),**details)])[-12:]
        elapsed=(datetime.now(timezone.utc)-datetime.fromisoformat(observation['first_at'])).total_seconds()
        # Commit the observation and recheck lease ownership before waiting.
        persist(value)
        # A ready library entry can precede its JPEG. Give only an entirely
        # empty pre-attachment history more time on the existing backoff.
        settling=(empty and kind=='original' and receipt.get('phase')=='ingest_intent'
                  and receipt.get('asset_id') and receipt.get('attempts')==0
                  and observation['observations']==len(receipt['readback_history'])
                  and all(r['outcome']=='empty' for r in receipt['readback_history']))
        if elapsed>=(600 if settling else 120) and observation['observations']>=3:
            raise ValueError('Supplier '+kind+' repeatedly differs from the archived JPG; automatic writes stopped.') from None
        delay=next(delays,None)
        if not empty or delay is None or elapsed>=20:
            raise ReadUnavailable('Supplier '+kind+' bytes are settling; rechecking the same retained asset before approval.')
        time.sleep(delay)
    observation=receipt.pop(key,None)
    if observation:
        receipt['readback_history']=(receipt.get('readback_history',[])+[
            dict(kind=kind,outcome='matched',at=prep.now(),previous_mismatches=observation['observations'],
                first_mismatch_at=observation['first_at'])])[-12:]
    return result


def run(value,provider,resolver,link,persist):
    """One recoverable pass. persist must commit with source/lease CAS fencing."""
    from prodigi_full_qa import check_draft_jpeg
    snap,order,item=guard(value,provider,resolver)
    receipt=value.get('api_artwork')
    if receipt and not receipt.get('phase'):
        # A failed guard may have saved scheduler backoff before any API intent.
        # Those counters are not an artwork checkpoint. Never adopt an unknown
        # or partially populated receipt as a fresh operation.
        if set(receipt)-{'recoveries','retry_at','edit_window_recovery_policy'}:
            raise ValueError('Incomplete API artwork checkpoint requires reconciliation.')
        receipt=None
    fresh=not receipt
    if fresh:
        authorised(value,snap,order,item)
        # Auto Editions owns colour management. Confirm the draft is a JPEG.
        if snap.get('draft_preparation'):check_draft_jpeg(snap)
        receipt=dict(value.get('api_artwork') or {},policy=POLICY,phase='prepared',source_sha256=snap['output']['sha256'],
            order_id=value['order_id'],item_id=value['item_id'],before=deepcopy(order),
            editable_state=dict(status=order.get('status'),actions=list(order.get('allowedActions') or []),
                policy='shared-editable-order-v1',checked_at=prep.now()),
            target_assets=deepcopy(item.get('assets') or []),name='SC-API-'+str(value['allocation_id'])+'-'+snap['output']['sha256'][:24]+'-'+str(value.get('reset_generation','initial'))[:8],
            attempts=0)
        value['api_artwork']=receipt;persist(value)
    if (receipt.get('policy')!=POLICY or receipt.get('source_sha256')!=snap['output']['sha256']
            or receipt.get('order_id')!=value['order_id'] or receipt.get('item_id')!=value['item_id']):
        raise ValueError('The API artwork checkpoint source or target identity changed.')
    from prodigi_api_siblings import reconcile
    reconcile(value,snap,order,item,resolver,persist)
    if receipt.get('phase')=='verified':return value
    # Older release recorded this exact explicit rejection without a typed
    # status. Reconcile it read-only; never repeat that PATCH to discover it.
    failure=value.get('last_failure') or {}
    legacy_rejection=(failure.get('code')=='api.artwork.ProdigiError'
        and failure.get('message')=='Supplier artwork update rejected (HTTP 409).')
    known_fallback=receipt.get('browser_fallback',{}).get('policy')==FALLBACK_POLICY
    if (receipt.get('phase')=='patch_intent' and (receipt.get('attempts')==1 or known_fallback)
            and (receipt.get('item_update_rejected')==409 or legacy_rejection)):
        if legacy_rejection:
            receipt['item_update_rejected']=409;persist(value)
        return prepare_browser_fallback(value,provider,resolver,persist)
    if not receipt.get('asset_id'):
        if receipt['phase']=='ingest_intent':
            rows=[r for r in provider.assets() if r.get('name') in (receipt['name'],receipt['name']+'.jpg')]
            if len(rows)>1:raise ValueError('Several API originals match this operation; review their identity.')
            if not rows:
                if receipt.get('prior_ingest_record'):
                    raise ValueError('Replacement ingestion acknowledgement unavailable. Reconcile the existing asset before retrying.')
                if not confirmed_absent(receipt,'ingest',prep.digest(item.get('assets') or []),persist,value):
                    raise ReadUnavailable('Waiting to reconcile the previous original ingestion.')
                receipt['phase']='prepared'
            else:
                receipt['asset_id']=rows[0]['id'];persist(value)
        if not receipt.get('asset_id'):
            # Older checkpoints must reconcile uncertain ingestion first.
            if not fresh and snap.get('draft_preparation'):check_draft_jpeg(snap)
            url=link(snap)
            if isinstance(url,tuple):url=url[0]
            receipt.update(phase='ingest_intent',ingest_at=prep.now());persist(value)
            row=provider.ingest(url,receipt['name'])
            receipt['asset_id']=row['id'];persist(value)
    asset_id=receipt['asset_id']
    stable_read(value,'original',lambda:verify_asset(provider,asset_id,snap),persist)
    snap,order,item=guard(value,provider,resolver)
    reconcile(value,snap,order,item,resolver,persist)
    if receipt['phase']=='patch_intent' and stable_read(value,'saved',lambda:verify_saved(provider,item,receipt,snap),persist):
        return finish(value,order,item,snap,persist)
    if item.get('assets',[])!=receipt['target_assets']:
        raise ValueError('The target artwork changed outside this operation; no replacement was repeated.')
    if receipt['phase']=='patch_intent':
        # Repeating this identical assignment cannot create or submit an order.
        # Only two stable reads of the original unchanged target permit it;
        # changed/late desired artwork is reconciled above, never overwritten.
        if not confirmed_absent(receipt,'patch',prep.digest(item.get('assets') or []),persist,value):
            raise ReadUnavailable('Waiting for the original item update acknowledgement; no repeat update was sent.')
    receipt.update(phase='patch_intent',patch_at=prep.now(),attempts=receipt.get('attempts',0)+1)
    value.update(status='API artwork uploading',message='Attaching the verified original to the existing supplier item.')
    persist(value)
    try:provider.attach(value['order_id'],value['item_id'],receipt['asset_id'])
    except ItemUpdateRejected:
        receipt['item_update_rejected']=409;persist(value)
        return prepare_browser_fallback(value,provider,resolver,persist)
    snap,latest,current=guard(value,provider,resolver)
    reconcile(value,snap,latest,current,resolver,persist)
    if not stable_read(value,'saved',lambda:verify_saved(provider,current,receipt,snap),persist):
        raise ReadUnavailable('Supplier artwork is still processing; saved state will be checked again.')
    return finish(value,latest,current,snap,persist)


def prepare_browser_fallback(value,provider,resolver,persist):
    """Reuse one verified library original; no upload, resume or submission."""
    snap,order,item=guard(value,provider,resolver);receipt=value['api_artwork']
    if (order.get('status') not in ('paused','on_hold') or receipt.get('phase')!='patch_intent'
            or not (receipt.get('attempts')==1 or receipt.get('browser_fallback',{}).get('policy')==FALLBACK_POLICY)
            or not unchanged(receipt['before'],order)):
        raise ValueError('Rejected artwork update cannot acquire browser attachment authority.')
    if (item.get('assets') or [])!=receipt['target_assets']:
        if stable_read(value,'saved',lambda:verify_saved(provider,item,receipt,snap),persist):
            return finish(value,order,item,snap,persist)
        raise ValueError('The rejected update target changed; no browser replacement was authorised.')
    authorised(value,snap,order,item)
    verify_asset(provider,receipt['asset_id'],snap)
    # Recheck after the original download. The browser repeats the same checks
    # at claim and before its single existing Save permit.
    fresh,latest,target=guard(value,provider,resolver)
    if fresh!=snap or latest!=order:
        raise ReadUnavailable('The rejected update changed during readback; checking again.')
    receipt.update(phase='browser_fallback',browser_fallback=dict(policy=FALLBACK_POLICY,
        asset_id=receipt['asset_id'],source_sha256=snap['output']['sha256'],at=prep.now(),reason='explicit_patch_409'))
    value.pop('last_failure',None)
    # This is deliberately not the legacy browser/API waiting status. Older
    # deployed workers must not consume a new retained-original handoff.
    value.update(status=FALLBACK_WAITING,message='Verified API original retained. Companion will attach it without uploading again.')
    persist(value);return value


ATTACHMENT_CHANGED='Verified API original attachment changed; no Save was authorised.'


def confirmed_empty_target(value,receipt,order,item):
    """Bind the retired replacement to its one independently proved empty successor."""
    from prodigi_browser import has_existing_artwork, business
    from prodigi_reset import replacement_allowed
    proof=value.get('reset_authorisation') or {}
    recovery=value.get('upload_recovery') or {}
    observed=value.get('missing_save_recovery') or {}
    slots=item.get('assets') or []
    if (receipt.get('item_update_rejected')!=409 or receipt.get('attempts')!=1
            or proof.get('recovery_policy')!='confirmed-empty-reset-save-v1'
            or not proof.get('previous_save_permitted_at') or not proof.get('generation')
            or not replacement_allowed(value,order,item) or has_existing_artwork(item)
            or any(value.get(k) for k in ('hidden','submission','write_intent','document_write_intent','merge_pending'))
            or observed.get('attempts')!=1 or not observed.get('recovered_at')
            or observed.get('slots_hash')!=prep.digest(slots)
            or observed.get('business_hash')!=prep.digest(business(order,item['id']))
            or recovery.get('empty_slots')!=slots or recovery.get('before')!=proof['before']
            or not receipt.get('asset_id') or recovery.get('asset_id')!=receipt['asset_id']
            or recovery.get('filename')!=receipt.get('name')
            or not observed.get('source_sha256')==recovery.get('source_sha256')==receipt.get('source_sha256')):
        return False
    return any(old.get('used_at') and old.get('assets')==receipt['target_assets']
               and all(old.get(k)==proof[k] for k in ('generation','order_id','item_id'))
               for old in value.get('reset_authorisation_history',[]))


def fallback_original(value,provider,snap,order,item):
    receipt=value.get('api_artwork') or {};fallback=receipt.get('browser_fallback') or {}
    if (fallback.get('policy')!=FALLBACK_POLICY or receipt.get('phase')!='browser_fallback'
            or fallback.get('asset_id')!=receipt.get('asset_id')
            or fallback.get('source_sha256')!=snap['output']['sha256']
            or receipt.get('source_sha256')!=snap['output']['sha256']
            or receipt.get('order_id')!=value['order_id'] or receipt.get('item_id')!=value['item_id']
            or not unchanged(receipt['before'],order)):
        raise ValueError(ATTACHMENT_CHANGED)
    if (value.get('missing_save_recovery') or {}).get('recovered_at') and value.get('reset_authorisation'):
        if not confirmed_empty_target(value,receipt,order,item):
            raise ValueError('The confirmed empty artwork recovery changed. Review this same item.')
    elif (item.get('assets') or [])!=receipt['target_assets']:
        raise ValueError(ATTACHMENT_CHANGED)
    authorised(value,snap,order,item)
    verify_asset(provider,receipt['asset_id'],snap)
    return receipt['asset_id']


def recover_unused_fallback(value,provider,resolver):
    """Retire an interrupted unused attachment token, never a permitted Save."""
    from prodigi_browser import checked,business
    browser=value.get('browser') or {}
    if (browser.get('started') is not False or not browser.get('lease_required')
            or any(value.get(k) for k in ('submission','write_intent','document_write_intent','hidden'))
            or (value.get('api_artwork') or {}).get('phase')!='browser_fallback'
            or value.get('api_attachment_recoveries',0)>=3):return False
    snap,order,item=checked(value,provider,resolver,False)
    if business(order,item['id'])!=browser.get('before'):return False
    asset=fallback_original(value,provider,snap,order,item)
    if asset!=browser.get('library_asset_id'):return False
    value.setdefault('browser_history',[]).append(dict(
        **{k:browser.get(k) for k in ('claimed_at','filename','started','last_stage')},
        reason='unused_api_attachment_interrupted'))
    value.pop('browser');value.pop('last_failure',None)
    value['api_attachment_recoveries']=value.get('api_attachment_recoveries',0)+1
    value.update(status=FALLBACK_WAITING,message='Retrying selection of the same verified API original; no upload or Save was repeated.')
    return True


def finish(value,order,item,snap,persist):
    receipt=value['api_artwork'];receipt.update(phase='verified',verified_at=prep.now())
    value.update(url_hash=prep.digest(item['assets'][0]['url']),write_intent=True)
    value['browser']=dict(api_artwork=True,started=True,verified=True,full_image_fit_verified=True,
        supplier_original_bytes_verified=True,original_sha256=snap['output']['sha256'],
        original_asset_id=receipt['asset_id'],retained_asset_id=receipt['asset_id'],
        retained_original_sha256=snap['output']['sha256'],verified_at=prep.now())
    if value.get('reset_authorisation'):value['reset_authorisation']['used_at']=prep.now()
    value.pop('last_failure',None)
    value.update(status='Awaiting dashboard QA',message='API artwork saved and exact archived bytes verified. Existing order QA continues.')
    persist(value)
    return value
