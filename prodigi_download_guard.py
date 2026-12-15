"""Separate Prodigi's production milestone from proof of printable artwork."""
import re
from urllib.parse import urlsplit
import prodigi_preparation as prep


def download_state(asset):
    return re.sub('[^a-z]', '', str(asset.get('status') or '').lower())


def valid_url(url):
    if not isinstance(url, str) or any(c.isspace() for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme == 'https' and bool(parsed.hostname) and parsed.username is None
    except ValueError:
        return False


def original_key(order, item):
    """Bind a fresh byte check to this exact draft slot, including its URL."""
    return str(order['id']), str(item['id']), prep.digest(item['assets'][0])


def proved_pending(order, item, originals):
    return (order.get('status') == 'draft'
            and item['assets'][0].get('status') == 'NotYetDownloaded'
            and original_key(order, item) in originals)


def check_group(order, *, originals=()):
    """An editor preview or an image library entry alone cannot authorise a POST."""
    if order.get('issues'):
        raise ValueError('Prodigi reports an issue. Review this order before submission.')
    for item in order['items']:
        assets = item.get('assets') or []
        if (not isinstance(assets, list) or len(assets) != 1 or not isinstance(assets[0], dict)
                or assets[0].get('printArea') != 'default'
                or not valid_url(assets[0].get('url'))
                or (str(assets[0].get('status')).casefold() != 'complete'
                    and not proved_pending(order, item, originals))):
            raise ValueError('Verify the production download for every numbered print before submission.')


def record_production(value, order, item, next_at):
    """Called only after external_item verifies supplier, allocation and product."""
    receipt = value['submission']
    if str(order.get('merchantReference')) != receipt['merchant_reference']:
        raise ValueError('Supplier order reference changed.')
    stamp = prep.now()
    receipt.update(supplier_status=order['status'], checked_at=stamp)
    if order['status'] in {'in_production', 'partially_shipped', 'shipped', 'completed'}:
        receipt['finalised'] = True
        receipt.setdefault('finalised_at', stamp)
    asset = item['assets'][0]
    state = download_state(asset)
    if state in {'error', 'failed', 'downloadfailed', 'failedtodownload', 'assetfailedtodownload'}:
        kind = 'artwork_download'
        reason = 'Prodigi failed to download this print. Contact support with the numbered original.'
    elif (not valid_url(asset.get('url')) or asset.get('printArea') != 'default'
          or str(asset.get('status')).casefold() not in {'downloaded', 'complete', 'success'}):
        kind = 'artwork_unconfirmed'
        reason = 'Prodigi has not confirmed the production image for this print.'
    elif order.get('issues') and order['status'] not in {'shipped', 'completed'}:
        kind = 'supplier_reported_issue'
        reason = 'Prodigi reports an issue with this order. Check the production files.'
    else:
        return False

    if (value.get('production_review') or {}).get('support_contacted') is True:
        reason = reason.split(' Contact support')[0] + ' Support contacted. Awaiting Prodigi verification.'
    issue = dict(active=True, kind=kind, detected_at=stamp)
    value['supplier_sync'] = dict(status=order['status'], checked_at=stamp,
                                  next_at=next_at, artwork_issue=issue)
    value.update(status='Needs review', message=reason + ' Do not submit again.')
    return True


def issue_label(value):
    issue = (((value or {}).get('supplier_sync') or {}).get('artwork_issue') or {})
    if not issue.get('active'):
        return ''
    return {
        'artwork_download': 'download failed',
        'artwork_unconfirmed': 'awaiting image',
        'supplier_reported_issue': 'supplier issue',
        'awaiting_support_verification': 'verify repair',
        'external_artwork_changed': 'verify artwork',
    }.get(issue.get('kind'), '')
