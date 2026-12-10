"""Recover known pre-Save upload waits on the same independently checked draft.

Never recovers a consumed Save, a changed supplier item or a submitted order.
Transient UI waits back off without holding the Orders queue or discarding JPGs.
"""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import logging
import re

import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_stage as stages
from orders_execution_errors import ACK_UNAVAILABLE_CODE, TRANSIENT_ACK_ERRORS, transient_artwork_ack

ERRORS = {
    'The supplier original-retention control is unavailable. No artwork was saved.',
    'The supplier original-retention state is unknown. No artwork was saved.',
    'The uploaded JPG has no retained library identity. No artwork was saved.',
    'The uploaded JPG retained identity differs. No artwork was saved.',
    'The expected Prodigi control did not finish loading.',
    'Prodigi did not reach the expected upload state.',
    'Prodigi image library authentication expired before image selection.',
    'The uploaded image did not become available in the Prodigi picker.',
    'Prodigi image upload did not finish within the allowed time.',
    'Prodigi image library stayed busy after the uploaded image became available.',
    'Prodigi image selection did not finish after the verified library image became ready.',
    'The pinned JPG is unavailable.',
    'Pinned artwork transfer interrupted.',
    'Failed to fetch',
    'The exact Prodigi order page did not become ready; check its loading or sign-in state.',
    'The woken order page did not expose its identity.',
    'Prodigi sign-in expired. Sign into Prodigi in Edge, then recheck this same order to resume. No supplier action was repeated.',
    'The draft changed before Save.',
    'The supplier browser response was interrupted. Verify the saved order before continuing.',
    'The supplier order tab closed. Verify its saved state before continuing.',
    'Prodigi image processing stopped responding before Save.',
}
STAGES = {'download','open','signin','readiness','row','editor','picker','transfer','uploaded','orientation','permit'}
LEGACY_READBACK_MESSAGE = 'Supplier order changed or Save was not permitted. Review this exact draft. Browser stage: readback.'
PAGE_EDITOR_ERROR = 'An existing editor requires manual review.'


class ChangedDraft(ValueError):
    def __init__(self,fields):
        super().__init__('The empty upload recovery business details changed.')
        self.fields=fields


def clear_deferred_retry(value):
    """Call only after independently verifying the same unused, empty item.

    Older defer() calls put a cooldown in the recovery-proof field. That exact
    metadata-only shape carries no authority. Keep every substantive proof;
    changed, incomplete or consumed proof must still fail its normal checks.
    """
    marker=value.get('upload_recovery')
    if isinstance(marker,dict) and set(marker)=={'retry_at'}:
        value.pop('upload_recovery')
    value.pop('upload_retry_at',None)


def recoverable_receipt(value):
    receipt=value.get('browser') or {}
    if receipt.get('last_stage')=='page' and receipt.get('client_error')==PAGE_EDITOR_ERROR:return True
    if transient_artwork_ack(receipt):return True
    if receipt.get('last_stage') in STAGES and receipt.get('client_error') in ERRORS:return True
    # Older workers resumed a persisted plan without completion evidence as a
    # bare readback. Recognise only that exact unchanged, unconsumed receipt;
    # recover_one still revalidates the live source, order and empty asset slots.
    failure=value.get('last_failure') or {}
    return (receipt.get('last_stage')=='readback' and not receipt.get('client_error')
        and receipt.get('readback_changed_fields')==[]
        and failure.get('stage')=='artwork.readback' and failure.get('error_type')=='ValueError'
        and failure.get('message')==LEGACY_READBACK_MESSAGE)


def pending(value):
    receipt=value.get('browser') or {}
    return (value.get('upload_retry_pending') is True and value.get('status')=='Needs review'
        and receipt.get('started') is False and not receipt.get('verified')
        and recoverable_receipt(value)
        and not any(value.get(k) for k in ('submission','write_intent','document_write_intent','hidden')))


def reusable_asset(provider, filename, snap, *, assets=None):
    """A name alone is insufficient: verify metadata and the original JPG bytes."""
    matches = [a for a in (provider.assets() if assets is None else assets)
               if a.get('name') in (filename, filename.removesuffix('.jpg'))]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('The previous uploaded JPG is ambiguous; review its library entry.')
    asset = matches[0]
    dims = asset.get('dimensions') or {}
    if (asset.get('sizeBytes') != snap['output']['bytes'] or asset.get('mimeType') != 'image/jpeg'
            or [dims.get('widthPx'), dims.get('heightPx')] != snap['dimensions']):
        raise ValueError('The previous uploaded JPG metadata changed.')
    if not re.fullmatch(r'[A-Za-z0-9-]{1,100}', str(asset.get('id', ''))):
        raise ValueError('The previous uploaded JPG identity is invalid.')
    asset_id=str(asset['id']);url=asset.get('url')
    if not url:
        # v5 list metadata omits the original URL. Resolve only this exact asset;
        # neither a matching filename nor a successful GET proves its bytes.
        original=provider.asset(asset_id)
        if (not isinstance(original,dict) or original.get('id') not in (None,asset_id)
                or not isinstance(original.get('url'),str) or not original['url']):
            raise ValueError('The previous uploaded JPG original is unavailable.')
        url=original['url']
    return asset_id if browser.verify_file(url, snap['output']) else None


def reusable_upload(provider, value, receipt, previous, snap):
    """Retain a completed upload across later pre-Save page-opening failures."""
    names=[receipt['filename']]
    if previous.get('source_sha256')==snap['output']['sha256']:
        names.append(previous.get('filename'))
    prefix=f'SC-{value["allocation_id"]}-{snap["job_id"][:16]}-'
    for row in reversed((value.get('browser_history') or [])[-8:]):
        if (row.get('started') is False and row.get('last_stage') in STAGES
                and row.get('source_sha256',snap['output']['sha256'])==snap['output']['sha256']):
            names.append(row.get('filename'))
    assets=provider.assets()
    for name in dict.fromkeys(names):
        if not isinstance(name,str) or not re.fullmatch(re.escape(prefix)+r'[a-f0-9]{8}\.jpg',name):continue
        asset_id=reusable_asset(provider,name,snap,assets=assets)
        if asset_id:return name,asset_id
    return receipt['filename'],None


def recover(user,*,preserve_editor_supported=False):
    prep.require_user(user)
    from companion_poll_transaction import connection
    from orders_execution import POLICY
    with connection(prep.connect) as conn, conn.cursor() as cur:
        cur.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status'='Needs review'
            AND value->'browser'->>'started'='false'
            AND COALESCE(value->'signin_wait'->>'state','')<>'waiting'
            AND ((value->'browser'->>'last_stage'=ANY(%s)
                AND value->'browser'->>'client_error'=ANY(%s))
              OR (value->'browser'->>'last_stage'='download'
                AND value->'browser'->>'lease_required'='true'
                AND (value->'browser'->>'client_error_code'=%s
                     OR (COALESCE(value->'browser'->>'client_error_code','')=''
                         AND value->'browser'->>'client_error'=ANY(%s)))
                AND value->'browser'->'readback_changed_fields'='[]'::jsonb)
              OR (%s AND value->'browser'->>'last_stage'='page'
                AND value->'browser'->>'client_error'=%s)
              OR (value->'browser'->>'last_stage'='readback'
                AND COALESCE(value->'browser'->>'client_error','')=''
                AND value->'browser'->'readback_changed_fields'='[]'::jsonb
                AND value->'last_failure'->>'stage'='artwork.readback'
                AND value->'last_failure'->>'error_type'='ValueError'
                AND value->'last_failure'->>'message'=%s))
            AND NOT value ? 'submission' AND NOT COALESCE((value->>'hidden')::boolean,false)
            AND NOT EXISTS (SELECT 1 FROM app_settings lease
                WHERE lease.key='orders_execution:'||(app_settings.value->>'allocation_id')||':artwork'
                  AND lease.value->>'policy'=%s
                  AND lease.value->>'claim'=app_settings.value->'browser'->>'token_hash'
                  AND (lease.value->>'lease_until')::timestamptz>now())
            AND COALESCE((value->>'upload_retry_at')::timestamptz,
                (value->'upload_recovery'->>'retry_at')::timestamptz,'epoch')<now()
            ORDER BY updated_at LIMIT 2""", (list(STAGES), list(ERRORS), ACK_UNAVAILABLE_CODE, list(TRANSIENT_ACK_ERRORS), preserve_editor_supported, PAGE_EDITOR_ERROR, LEGACY_READBACK_MESSAGE, POLICY))
        keys = [row['key'] for row in cur.fetchall()]
    recovered = 0
    for key in keys:
        try:
            result = recover_one(key,**({'preserve_editor_supported':True} if preserve_editor_supported else {}))
            recovered += bool(result)
            if not result:defer(key,'not_eligible')
        except Exception as error:
            # One unavailable draft must not cancel other ready orders' poll.
            logging.getLogger(__name__).warning('Orders upload recovery deferred kind=%s', type(error).__name__)
            reason=('verification_raced' if isinstance(error,stages.Changed) else
                'business_changed' if isinstance(error,ChangedDraft) else 'dependency_'+type(error).__name__)
            if str(error).startswith('Changed sibling artwork'):reason='sibling_artwork_unverified'
            if str(error).startswith('Changed sibling product'):reason='sibling_product_unverified'
            try:defer(key,reason,getattr(error,'fields',()))
            except Exception:pass # Database outage is retried by the next poll.
    return recovered


@stages.stale_result(None)
def defer(key, reason='verification_unavailable', fields=()):
    """Rotate an unavailable/changed candidate so it cannot starve later orders."""
    with stages.edit(browser.LOCK) as cur:
        value=browser.read(cur,key)
        if value.get('status')!='Needs review' or (value.get('browser') or {}).get('started') is not False:return
        value.pop('upload_retry_pending',None) # A changed/unsupported candidate must stay visible for review.
        # A failed dependency check cannot manufacture or alter recovery proof.
        # Expected sibling progress during a long readback needs a fresh check,
        # not the dependency/unsupported-state cooldown. No proof is retained.
        seconds=60 if reason=='verification_raced' else 900
        value['upload_retry_at']=(datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()
        value['upload_recovery_check']=dict(at=prep.now(),code=reason,changed_fields=list(fields)[:40])
        browser.save(cur,key,value)


def recover_one(key,*,preserve_editor_supported=False):
    provider, resolver, _, sandbox = browser.context(key)
    if sandbox:
        return False
    with stages.edit(browser.LOCK,allow_tracking_backoff=True) as cur:
        value = browser.read(cur, key)
        receipt = value.get('browser') or {}
        previous = value.get('upload_recovery') or {}
        editor_wait=receipt.get('last_stage')=='page' and receipt.get('client_error')==PAGE_EDITOR_ERROR
        if editor_wait and not preserve_editor_supported:return False
        if (value.get('status') != 'Needs review' or receipt.get('started') is not False
                or (value.get('signin_wait') or {}).get('state') == 'waiting'
                or receipt.get('verified') or not recoverable_receipt(value)
                or any(value.get(k) for k in ('submission','write_intent','document_write_intent','hidden'))):
            return False
        retry_at=value.get('upload_retry_at') or previous.get('retry_at')
        if retry_at and datetime.fromisoformat(retry_at) > datetime.now(timezone.utc):
            return False
        from orders_execution import read, alive
        if alive(value, read(cur,value,'artwork'), 'artwork'):return False
        snap, order, item = browser.checked(value, provider, resolver, False)
        if browser.has_existing_artwork(item) or (item.get('assets') or []) != receipt.get('empty_slots', []):
            return False
        before,verified = verified_baseline(cur,value,order,item,provider,resolver)
        filename,asset_id = reusable_upload(provider,value,receipt,previous,snap)
        attempts = previous.get('attempts', 0) + 1
        recovery = dict(attempts=attempts, retry_at=(datetime.now(timezone.utc) +
            timedelta(seconds=min(900, 60 * 2 ** min(attempts - 1, 4)))).isoformat(),
            source_sha256=snap['output']['sha256'], filename=filename,
            asset_id=asset_id, before=before, verification=verified,
            empty_slots=deepcopy(receipt.get('empty_slots', [])))
        if editor_wait or previous.get('preserve_existing_editor'):
            recovery['preserve_existing_editor']=True
        value['browser_history'] = (value.get('browser_history', []) + [
            {**{k:receipt.get(k) for k in ('claimed_at','filename','started','last_stage','client_error')},
             'source_sha256':snap['output']['sha256']}])[-8:]
        # Removing the old token and recording the replacement proof commit together.
        value.pop('browser'); value.pop('last_failure', None)
        value.pop('upload_retry_pending',None)
        value.pop('upload_retry_at',None)
        value.pop('upload_recovery_check',None)
        value.update(upload_recovery=recovery, status=browser.WAITING,
            message='Recovering this unchanged empty item; reusing the verified uploaded JPG when available. No Save was repeated.')
        browser.save(cur, key, value)
        return True


def retire_expired_handoff(cur,value,provider,resolver,*,order=None):
    """Retire an expired unused claim with its freshly verified queue transition."""
    from orders_execution import read,alive,SECONDS
    receipt=value.get('browser') or {}
    if (value.get('status')!='Browser uploading' or receipt.get('lease_required') is not True
            or receipt.get('started') is not False or receipt.get('verified')
            or value.get('reset_authorisation')
            or (value.get('last_failure') or {}).get('code')=='execution.artwork.RetryExhausted'
            or (value.get('signin_wait') or {}).get('state')=='waiting'
            or any(value.get(k) for k in ('submission','write_intent','document_write_intent','hidden'))):return False
    try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds()
    except (KeyError,TypeError,ValueError):return False
    if age<=SECONDS or alive(value,read(cur,value,'artwork'),'artwork'):return False
    from inbox_companion import submission_guard
    submission_guard(value)
    snap=browser.snapshot(value,resolver,False)
    if order is None:order=provider.order(value['order_id'])
    item=prep.validate_order(order,snap,value['order_id'],value['item_id'],binding=value.get('consolidation_binding'))
    if (browser.has_existing_artwork(item) or (item.get('assets') or [])!=receipt.get('empty_slots',[])):
        return False
    prefix=f'SC-{value["allocation_id"]}-{snap["job_id"][:16]}-'
    if not re.fullmatch(re.escape(prefix)+r'[a-f0-9]{8}\.jpg',str(receipt.get('filename',''))):return False
    previous=value.get('upload_recovery') or {}
    if previous.get('source_sha256') not in (None,snap['output']['sha256']):return False
    before,verification=verified_baseline(cur,value,order,item,provider,resolver)
    proof={**previous,'source_sha256':snap['output']['sha256'],'filename':receipt['filename'],
        'asset_id':receipt.get('library_asset_id'),'before':before,
        'empty_slots':deepcopy(item.get('assets') or []),'retry_at':prep.now(),
        'verification':verification,'retirement_policy':'expired-unused-artwork-v1'}
    clear_deferred_retry(value)
    value['browser_history']=(value.get('browser_history',[])+[dict(
        **{k:receipt.get(k) for k in ('claimed_at','filename','started','last_stage')},
        reason='expired_unused_handoff')])[-8:]
    count=value.get('unacknowledged_handoff_recoveries',0)
    value.pop('browser');value.pop('upload_retry_pending',None);value.pop('last_failure',None)
    value.update(upload_recovery=proof,unacknowledged_handoff_recoveries=count+1,
        status=browser.WAITING,message='Expired unused handoff retired after fresh source and empty-item verification. Queued for a new guarded upload.')
    if count>=3:
        value.update(status='Needs review',message='The companion did not acknowledge three replacement handoffs. This item has yielded the queue; check the desktop connection.')
        prep.record_failure(value,'execution.artwork',value['message'],'RetryExhausted')
    return True


def verified_baseline(cur,value,order,item,provider,resolver,*,before=None):
    """Adopt independently proved sibling progress before a new empty claim.

    No Save authority is created here. The old token is retired atomically, and
    claim and permit pin the entire new response again, including quote amounts.
    """
    from prodigi_reset import selected_sibling_baseline,same_reset_business
    before=deepcopy(value['browser']['before'] if before is None else before)
    original=deepcopy(before)
    current=browser.business(order,item['id'])
    if before==current:return before,{}
    from prodigi_units import verified_baseline as separated_baseline
    before,splits=separated_baseline(cur,value,before,order,resolver)
    selected,products=selected_sibling_baseline(cur,
        {'allocation_id':value['allocation_id'],'reset_authorisation':{'before':before}},
        order,item['id'],resolver)
    baseline,artworks=browser.verified_sibling_baseline(cur,
        {'allocation_id':value['allocation_id'],'browser':{'before':selected}},
        order,item['id'],provider,resolver)
    if not same_reset_business(baseline,current):
        from prodigi_product_browser import changed_fields
        raise ChangedDraft(changed_fields(baseline,current))
    return current,dict(policy='verified-sibling-upload-v1',before_sha256=prep.digest(original),
        verified_selected_siblings=products,verified_siblings=artworks,verified_unit_splits=splits,checked_at=prep.now())
