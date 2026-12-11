"""Owner Reset readback for an expired product selection with no artwork Save.

No supplier writes or fabricated selection success. Retire the old token only
after independent current allocation, product and whole-order verification.
"""
from copy import deepcopy
from datetime import datetime,timezone
import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_stage as stages


def same_allocation_revision(before,after):
    """Only artwork revisions/exports can differ; all order business stays pinned."""
    left,right=deepcopy(prep.source_view(before)),deepcopy(prep.source_view(after))
    required=('allocation_id','order_id','line_id','ordinal','variant_id','number','total','source','preparation')
    if any(not isinstance(v.get('identity'),dict) or any(k not in v['identity'] for k in required) for v in (left,right)):
        return False
    for value in (left,right):
        for key in ('job_id','output','dimensions','production_evidence'):value.pop(key,None)
        identity=value.get('identity') or {}
        for key in ('preparation','production_policy','final_export'):identity.pop(key,None)
        source=identity.get('source') or {}
        if not isinstance(source,dict) or not source.get('product_gid') or not source.get('file_id'):return False
        for key in ('revision','content_hash'):source.pop(key,None)
    return left==right


def retire_for_reset(user,key):
    prep.require_user(user)
    with stages.edit(browser.LOCK) as cur:
        value=browser.read(cur,key);receipt=value.get('product_browser') or {}
        if (value.get('status')!='Needs review' or receipt.get('started') is not True
                or receipt.get('verified') or value.get('hidden')
                or any(value.get(k) for k in ('browser','write_intent','submission','api_artwork'))
                or (value.get('signin_wait') or {}).get('state')=='waiting'):
            return False
        try:expired=(datetime.now(timezone.utc)-datetime.fromisoformat(receipt['permitted_at'])).total_seconds()>900
        except (KeyError,ValueError,TypeError):return False
        if not expired:return False
        if prep.digest(value.get('snapshot'))!=value.get('fingerprint'):return False
        if receipt.get('lease_required'):
            from orders_execution import read,alive
            if alive(value,read(cur,value,'product'),'product'):return False
        from inbox_companion import submission_guard
        submission_guard(value)
        fresh,preparing=prep.preparation_snapshot(user,value['allocation_id'])
        if preparing or not same_allocation_revision(value['snapshot'],fresh):return False
        provider,resolver,_,sandbox=browser.context(key)
        if sandbox:return False
        order=provider.order(value['order_id'])
        from prodigi_submission import FINALISED
        if (order.get('charges') or order.get('shipments') or order.get('status') in FINALISED
                or any(h.get('status') in ('in_production','partially_shipped','shipped','completed') for h in order.get('statusHistory') or [])):
            return False
        item=prep.validate_order(order,fresh,value['order_id'],value['item_id'],allow_unselected=True,
            binding=value.get('consolidation_binding'))
        if browser.has_existing_artwork(item):return False
        # Product selection excludes only the target product fields. Every
        # sibling change needs its own current product/Save/original-byte proof.
        baseline,uploaded,selected=browser.verified_sibling_progress(cur,
            {**value,'browser':{'before':receipt['before']}},order,item['id'],provider,resolver)
        from prodigi_product_browser import business
        current=business(order,item['id'])
        # Provider null quote pairs represent an unpriced blank. A later quote
        # still has to pass the existing strict amount/currency-pair validator.
        for document in (baseline,current):
            for row in document.get('items',[]):
                if all(row.get(k) is None for k in ('unitPrice','lineTotal')):
                    row.pop('unitPrice',None);row.pop('lineTotal',None)
        from prodigi_reset import same_reset_business
        if not same_reset_business(baseline,current):return False
        # Repeat the source read after potentially slow supplier-byte readbacks.
        if not prep.same_source(fresh,prep.resolve(value['allocation_id'])):return False
        if browser.business(provider.order(value['order_id']),item['id'])!=browser.business(order,item['id']):return False
        proof=dict(policy='owner-reset-product-readback-v1',at=prep.now(),
            business_hash=prep.digest(browser.business(order,item['id'])),
            replacement_fingerprint=prep.digest(fresh),verified_upload_siblings=uploaded,
            verified_product_siblings=selected)
        value['product_browser_history']=(value.get('product_browser_history',[])+[
            {**deepcopy(receipt),'retired_for_reset':proof}])[-20:]
        value.pop('product_browser');value.pop('last_failure',None)
        # Stay outside automatic admission until reset_order commits its fresh
        # source and one-time replacement authority under the submission lock.
        value.update(status='Needs review',message='Expired product selection reconciled for owner Reset; supplier artwork remains empty.')
        browser.save(cur,key,value)
        return True
