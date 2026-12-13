"""Require downloadable print pixels, independently of library metadata.

GET only. No supplier writes, regenerated artwork or submission authority.
"""
from tempfile import TemporaryFile
from urllib.parse import urlsplit,parse_qs
import re
import warnings

from prodigi_client import ReadUnavailable

MAX_BYTES=256*1024*1024
POLICY='downloaded-production-image-v1'


def approved(url):
    p=urlsplit(url)
    if (p.scheme!='https' or p.username or p.password or p.port not in (None,443)
        or p.fragment or not (p.hostname in ('live-services.pwinty.com','productimagegenerator.services.prodigi.com')
                              or (p.hostname or '').endswith('.blob.core.windows.net'))):
        raise ValueError('The supplier print-image location is not approved.')
    return p


def download(url,*,dimensions=None):
    import requests
    from PIL import Image,UnidentifiedImageError
    origin=approved(url)
    def get(target):
        try:
            return requests.get(target,stream=True,timeout=(5,90),allow_redirects=False,
                                headers={'Cache-Control':'no-cache','Pragma':'no-cache'})
        except requests.RequestException:
            raise ReadUnavailable('Supplier production image download is temporarily unavailable; submission is blocked.') from None
    response=get(url)
    if response.status_code==302 and origin.hostname=='live-services.pwinty.com':
        target=response.headers.get('Location','');response.close()
        if not (approved(target).hostname or '').endswith('.blob.core.windows.net'):
            raise ValueError('The supplier print-image redirect is not approved.')
        response=get(target)
    with response:
        if response.status_code!=200:
            raise ReadUnavailable(f'Supplier production image is not download-ready (HTTP {response.status_code}); submission is blocked.')
        content_type=response.headers.get('Content-Type','').split(';',1)[0].strip().lower()
        if content_type not in ('image/png','image/jpeg'):
            raise ReadUnavailable('Supplier production image returned no usable image; submission is blocked.')
        declared=response.headers.get('Content-Length')
        if declared is not None and (not declared.isdigit() or not 0<int(declared)<=MAX_BYTES):
            raise ReadUnavailable('Supplier production image has no valid body; submission is blocked.')
        with TemporaryFile() as body:
            count=0
            def blocks():
                try:yield from response.iter_content(1024*1024)
                except requests.RequestException:
                    raise ReadUnavailable('Supplier production image download was interrupted; submission is blocked.') from None
            for block in blocks():
                count+=len(block)
                if count>MAX_BYTES:raise ValueError('Supplier production image exceeds the verification limit.')
                body.write(block)
            if not count or (declared is not None and not response.headers.get('Content-Encoding') and count!=int(declared)):
                raise ReadUnavailable('Supplier production image is incomplete; submission is blocked.')
            body.seek(0)
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',Image.DecompressionBombWarning)
                    with Image.open(body) as image:
                        size=list(image.size);format=image.format
                        if (format not in ('PNG','JPEG') or min(size)<100 or size[0]*size[1]>128_000_000
                            or dimensions is not None and size!=list(dimensions)):
                            raise ValueError('Supplier production image dimensions or encoding differ from the saved print.')
                        image.verify()
            except (UnidentifiedImageError,OSError,SyntaxError,Image.DecompressionBombError):
                raise ReadUnavailable('Supplier production image is corrupt or empty; submission is blocked.') from None
    return dict(policy=POLICY,bytes=count,dimensions=size,format=format)


def verify_item(value,snapshot,item):
    import prodigi_browser as browser
    import prodigi_preparation as prep
    assets=item.get('assets') or []
    if len(assets)!=1 or assets[0].get('printArea')!='default':
        raise ValueError('The exact production artwork is unavailable.')
    url=assets[0].get('url','')
    if approved(url).hostname=='productimagegenerator.services.prodigi.com':
        browser.original_file(url,snapshot['dimensions'])
        geometry=parse_qs(urlsplit(url).query)['variant'][0]
        match=re.fullmatch(r'cover:(\d+)x(\d+)',geometry)
        evidence=download(url,dimensions=[int(match[1]),int(match[2])])
    else:
        if browser.verify_file(url,snapshot['output']) is not True:
            raise ReadUnavailable('Supplier production original is unavailable; submission is blocked.')
        evidence=dict(policy=POLICY,bytes=snapshot['output']['bytes'],dimensions=snapshot['dimensions'],format='JPEG')
    # Preflight compares the entire saved unit to its SQL reservation. A GET
    # must not mutate that candidate before the comparison/intent is committed.
    return {**evidence,'checked_at':prep.now(),
            'source_sha256':snapshot['output']['sha256'],'url_hash':prep.digest(url)}


def reported_issue(order,item):
    """Only supplier-reported failures; missing matching data is not failure."""
    failed={'error','failed','downloadfailed','failedtodownload','assetfailedtodownload'}
    for asset in item.get('assets') or []:
        state=re.sub('[^a-z]','',str(asset.get('status','')).lower())
        if state in failed:return 'artwork_download'
    if order.get('issues') and order.get('status') not in ('shipped','completed'):
        return 'supplier_reported_issue'
    return ''
