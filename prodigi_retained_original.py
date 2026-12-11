"""Require a retained, checksum-verified original before an artwork Save.

Temporary picker uploads are not library assets. Their processed images can
survive deletion of the uploaded original; they cannot prove the original JPG.
"""
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qs
import re

import prodigi_preparation as prep

MISSING = 'The numbered JPG was not retained in the supplier library. No Save was permitted.'
TEMPORARY_HOST = 'imagelibraryimagessalive.blob.core.windows.net'
UUID = r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}'
STAMP = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?Z'


def verify(provider, asset_id, filename, snapshot):
    """A browser hint selects a GET; server metadata and bytes grant authority."""
    from prodigi_browser import verify_file
    if asset_id is None:
        # The picker can auto-attach and close before a tile is observable.
        # A complete library read must find one exact handoff filename; then
        # GET that original and verify its fresh metadata and complete bytes.
        matches = [row for row in provider.assets()
                   if row.get('name') in (filename, filename.removesuffix('.jpg'))]
        if len(matches) != 1:
            raise ValueError(MISSING)
        asset_id = matches[0].get('id')
    if not isinstance(asset_id, str) or not re.fullmatch(UUID, asset_id):
        raise ValueError(MISSING)
    asset = provider.asset(asset_id)
    if not isinstance(asset, dict) or asset.get('id') != asset_id:
        raise ValueError(MISSING)
    dimensions=asset.get('dimensions') or {}
    stream_dimensions=asset.get('dimensions') is None and asset.get('status')=='ready'
    # GET /assets/{id} omits sizeBytes even though the library listing has it.
    # The complete original read independently enforces both its byte count
    # and SHA; absence of that optional metadata is not a failed verification.
    if (asset.get('name') not in (filename,filename.removesuffix('.jpg'))
            or asset.get('mimeType')!='image/jpeg'
            or not stream_dimensions and [dimensions.get('widthPx'),dimensions.get('heightPx')]!=snapshot['dimensions']
            or (asset.get('sizeBytes') is not None and asset['sizeBytes']!=snapshot['output']['bytes'])
            or not isinstance(asset.get('url'),str) or not asset['url']
            or verify_file(asset['url'],{**snapshot['output'],'expected_dimensions':snapshot['dimensions']}
                if stream_dimensions else snapshot['output']) is not True):
        raise ValueError(MISSING)
    return asset_id


def _temporary_blob(url, extension):
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.hostname != TEMPORARY_HOST
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.fragment
            or not re.fullmatch('/temporary/' + UUID + r'\.' + extension, parsed.path)):
        raise ValueError('Temporary supplier provenance is not recognised.')
    # Prodigi redirects to a versioned Azure blob with a read-only SAS. Keep
    # that exact signed URL; discarding its query loses the supplier's grant.
    # This permits neither another storage host/path nor arbitrary query data.
    if parsed.query:
        query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
        required = {'st', 'se', 'sp', 'sv', 'sr', 'sig'}
        if (len(parsed.query) > 2048 or not required <= set(query) <= required | {'versionId'}
                or any(len(values) != 1 for values in query.values())
                or query['sp'] != ['r'] or query['sr'] != ['b']
                or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', query['sv'][0])
                or not re.fullmatch(r'[A-Za-z0-9+/]{43}=', query['sig'][0])
                or any(not re.fullmatch(STAMP, query[key][0]) for key in ('st', 'se'))
                or ('versionId' in query and not re.fullmatch(STAMP, query['versionId'][0]))):
            raise ValueError('Temporary supplier read permission is not recognised.')
        # Reject impossible timestamps as well as malformed ones. Azure itself
        # still must return the expected image metadata and missing original.
        datetime.fromisoformat(query['sv'][0])
        times = {key: datetime.fromisoformat(query[key][0].replace('Z', '+00:00'))
                 for key in ('st', 'se', 'versionId') if key in query}
        if times['se'] <= times['st']:
            raise ValueError('Temporary supplier read permission is not recognised.')
    return url


def expired_temporary_upload(value, snapshot, order, item):
    """Evidence for an explicit owner Reset, never an automatic Save replay.

    A present, stable saved image and a missing temporary original permit an
    owner to replace that exact item. They never count as verified artwork.
    """
    import requests
    import prodigi_browser as browser
    receipt = value.get('browser') or {}
    if (value.get('status') != 'Needs review' or receipt.get('started') is not True
            or receipt.get('verified') or receipt.get('last_stage') not in ('save', 'readback')
            or receipt.get('companion_sha256') != snapshot['output']['sha256']
            or not prep.source_matches(value, snapshot)
            or any(value.get(k) for k in ('submission', 'hidden', 'certificate_url'))):
        return None
    try:
        if (datetime.now(timezone.utc) - datetime.fromisoformat(receipt['save_permitted_at'])).total_seconds() < 120:
            return None
    except (KeyError, ValueError, TypeError):
        return None
    assets = item.get('assets') or []
    if len(assets) != 1 or assets[0].get('printArea') != 'default' or not assets[0].get('url'):
        return None
    source = browser.original_file(assets[0]['url'], snapshot['dimensions'])
    parsed = urlsplit(source)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (parsed.scheme != 'https' or parsed.hostname != 'live-services.pwinty.com'
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.fragment or not re.fullmatch(r'/image-library/transform/[a-f0-9]{24}/image', parsed.path)
            or set(query) != {'access_token', 'preview'} or query['preview'] != ['false']
            or len(query['access_token']) != 1 or not query['access_token'][0]):
        return None
    try:
        with requests.get(source, stream=True, timeout=(5, 20), allow_redirects=False) as response:
            if response.status_code != 302:
                return None
            transformed = _temporary_blob(response.headers.get('Location', ''), 'png')
        with requests.get(transformed, stream=True, timeout=(5, 20), allow_redirects=False) as response:
            if (response.status_code != 200 or response.headers.get('x-ms-meta-is_truncated') != 'false'
                    or [response.headers.get('x-ms-meta-pixel_width'), response.headers.get('x-ms-meta-pixel_height')]
                    != [str(n) for n in snapshot['dimensions']]):
                return None
            original = _temporary_blob(response.headers.get('x-ms-meta-source_image_url', ''), 'jpg')
        with requests.get(original, stream=True, timeout=(5, 20), allow_redirects=False) as response:
            if response.status_code != 404:
                return None
    except requests.RequestException:
        return None
    return dict(policy='owner-reset-expired-temporary-original-v1',
                source_sha256=snapshot['output']['sha256'], original_unavailable=True,
                assets_hash=prep.digest(assets), business_hash=prep.digest(browser.business(order, item['id'])))
