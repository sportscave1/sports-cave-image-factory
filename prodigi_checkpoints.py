"""Read-only supplier evidence. Never persist invoice details or print URLs here."""
from functools import lru_cache

import prodigi_preparation as prep
from prodigi_download_guard import download_state, valid_url


def billing_reader():
    """One bounded billing GET per passive batch, even on a 403 or outage."""
    @lru_cache(maxsize=1)
    def read():
        try:
            rows = prep.Client().request('GET', '/billing/invoices?limit=100', listing=True)
            result = {}
            for row in rows:
                number = row.get('invoiceNumber')
                if isinstance(number, str) and number.strip():
                    result[number] = row.get('status') if number not in result else None
            return result
        except Exception:
            return {}
    return read


def payment(order, invoices):
    charges = order.get('charges')
    if any(isinstance(i,dict) and 'payment_required' in (i.get('code'),i.get('type'))
           for i in order.get('issues') or []):
        return 'review'
    if not isinstance(charges, list) or not charges:
        return 'unknown'
    numbers = set()
    for charge in charges:
        if not isinstance(charge, dict) or charge.get('chargeType') not in ('item', 'shipping'):
            return 'review'
        number = charge.get('prodigiInvoiceNumber')
        if not isinstance(number, str) or not number.strip():
            return 'unverified'
        numbers.add(number)
    statuses = invoices()
    if any(statuses.get(n) in ('cancelled', 'error') for n in numbers):
        return 'review'
    if all(statuses.get(n) == 'paid' for n in numbers):
        return 'paid'
    return 'unverified'


def asset_of(item):
    assets = (item or {}).get('assets')
    if isinstance(assets, list) and len(assets) == 1 and isinstance(assets[0], dict):
        return assets[0]
    return {}


def retrieval(asset):
    if download_state(asset) in {'error','failed','downloadfailed','failedtodownload','assetfailedtodownload'}:
        return 'failed'
    if not valid_url(asset.get('url')) or asset.get('printArea') != 'default':
        return 'unknown'
    if str(asset.get('status')).casefold() in {'complete','downloaded','success'}:
        return 'retrieved'
    return 'pending'


def revision(asset):
    # A changed URL is a new observation, never automatic proof of replacement.
    if not asset.get('url'):
        return None
    return prep.digest({k: asset.get(k) for k in ('id','assetId','printArea','url')})


def observe(value, order, item, *, matches, invoices=None):
    receipt = value['submission']
    asset = asset_of(item)
    previous = receipt.get('artwork_checkpoint') or {}
    current = revision(asset)
    prior = previous.get('digest')
    version = previous.get('revision', 0)
    if current and current != prior:
        version += 1
    receipt['artwork_checkpoint'] = dict(
        digest=current or prior, revision=version, retrieval=retrieval(asset),
        matched=bool(current and matches), checked_at=receipt['checked_at'])
    if invoices is not None:
        receipt['billing_checkpoint'] = dict(state=payment(order, invoices), checked_at=receipt['checked_at'])


def matches_original(value, item):
    asset = asset_of(item)
    if not asset or prep.digest(asset.get('url')) != value.get('url_hash'):
        return False
    before = (value.get('dashboard_qa') or {}).get('before') or {}
    original = [i for i in before.get('items') or [] if str(i.get('id')) == str(value.get('item_id'))]
    if len(original) != 1:
        return False
    pinned = asset_of(original[0])
    return all(not pinned.get(k) or pinned[k] == asset.get(k) for k in ('id', 'assetId'))


def display(value):
    receipt = (value or {}).get('submission') or {}
    artwork = receipt.get('artwork_checkpoint') or {}
    billing = receipt.get('billing_checkpoint') or {}
    return dict(payment=billing.get('state','unknown'), retrieval=artwork.get('retrieval','unknown'),
                matched=artwork.get('matched') is True, revision=artwork.get('revision',0),
                submitted=bool(receipt.get('confirmed') or receipt.get('supplier_status') in
                               ('submitted','in_production','partially_shipped','shipped','completed')))
