"""Reconcile only independently verified sibling product selections.

The target, source, assets and supplier mutation checkpoints stay pinned.
Unknown business changes remain terminal; no supplier writes happen here.
"""
from copy import deepcopy
import re


def reconcile(value,snap,order,item,resolver,persist):
    import prodigi_api_artwork as api
    import prodigi_preparation as prep
    import prodigi_browser as browser
    from prodigi_reset import selected_sibling_baseline
    from prodigi_product_browser import changed_fields
    receipt=value['api_artwork'];before=receipt['before']
    if api.unchanged(before,order):return
    previous=api.invariant(before);current=api.invariant(order)
    paths=changed_fields(previous,current)
    receipt['business_conflict']=dict(changed_fields=paths,at=prep.now())
    allowed=r'items\[\d+\]\.(sku|catalogueVariantId|catalogueProductId|attributes(?:\.[^.]+)*|name|productName|unitPrice(?:\.[^.]+)*|lineTotal(?:\.[^.]+)*)'
    if not paths or any(not re.fullmatch(allowed,path) for path in paths):
        persist(value)
        raise ValueError('API artwork draft changed outside verified sibling product selections.')
    with prep.connect() as conn,conn.cursor() as cur:
        baseline,selected=selected_sibling_baseline(cur,value,order,item['id'],resolver,
            before=browser.business(before,''),product_changes_only=True)
    if not selected or not api.unchanged(baseline,order):
        # Retain field paths, never customer values or supplier URLs in diagnostics.
        persist(value)
        raise ValueError('API artwork draft changed outside verified sibling product selections.')
    if not prep.same_source(snap,resolver(value['allocation_id'])):
        raise ValueError('The allocated artwork changed during sibling verification.')
    receipt['business_reconciliations']=(receipt.get('business_reconciliations',[])+[
        dict(at=prep.now(),policy='verified-sibling-products-v1',verified_siblings=selected,
             changed_fields=paths,before_hash=prep.digest(previous),after_hash=prep.digest(current))])[-5:]
    receipt['before']=deepcopy(order)
    receipt.pop('business_conflict',None)
    persist(value)
