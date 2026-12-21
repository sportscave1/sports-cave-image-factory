"""Restricted Prodigi v5 adapter for existing orders and audited cancellations.

No create operation. Verified numbered releases use a one-shot server permit. Submission has a separate owner-activated gate;
duplicate cancellation and numbered quantity/reference edits require durable
server workflows and independent readback. Live artwork API edits stay blocked.
"""
import os
import re
import requests
import time
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from threading import BoundedSemaphore

_READ_SLOTS=BoundedSemaphore(2)
from urllib.parse import urlencode


class ProdigiError(ValueError):
    pass


class ReadUnavailable(ProdigiError):
    """A transient read failure carries no evidence of a supplier mutation."""


def transient_read_status(message):
    """Recognise only the adapter's fixed error, including persisted failures."""
    for status in (500, 502, 503, 504):
        if message == f'Prodigi returned HTTP {status}; no replacement order was created.':
            return status
    return None


def identifier(value):
    value = str(value or '')
    if not re.fullmatch(r'[A-Za-z0-9-]{1,100}', value):
        raise ProdigiError('A verified Prodigi order/item ID is required.')
    return value


def read_retry_delay(response,attempt=0):
    raw=(getattr(response,'headers',{}) or {}).get('Retry-After','')
    try:return max(0,float(raw))
    except (TypeError,ValueError):
        try:return max(0,(parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds())
        except (TypeError,ValueError,OverflowError):return 1*(2**attempt)


class Client:
    def __init__(self, key=None, transport=None, *, mode='live'):
        if mode not in ('live', 'sandbox'):
            raise ProdigiError('Select live or sandbox explicitly.')
        self.key = key or os.getenv('PRODIGI_SANDBOX_API_KEY' if mode == 'sandbox' else 'PRODIGI_API_KEY', '')
        if not self.key:
            raise ProdigiError('The server Prodigi API key is not configured.')
        if self.key.startswith(('live_', 'sandbox_')) and not self.key.startswith(mode + '_'):
            raise ProdigiError('The API key belongs to a different environment.')
        # Prodigi's dashboards display raw UUID keys; v5 requires a mode prefix.
        if not self.key.startswith(mode + '_'):
            self.key = mode + '_' + self.key
        self.mode = mode
        self.transport = transport or requests.Session()
        # This is a server API client, independent of every person's browser
        # session. Do not retain/replay provider Set-Cookie responses either.
        if transport is None:
            import http.cookiejar
            class NoCookies(http.cookiejar.DefaultCookiePolicy):
                def set_ok(self, cookie, request): return False
                def return_ok(self, cookie, request): return False
            self.transport.cookies.set_policy(NoCookies())

    def request(self, method, path, body=None, *, listing=False):
        allowed = ((method == 'GET' and path == '/billing/invoices?limit=100' and listing and body is None)
                   or (method == 'GET' and re.fullmatch(r'/orders/[A-Za-z0-9-]{1,100}', path))
                   or (method == 'GET' and path.startswith('/orders?merchantReference=') and listing)
                   or (method == 'GET' and re.fullmatch(r'/assets\?limit=100(?:&offset=[1-9][0-9]{0,3})?',path) and listing)
                   or (method == 'GET' and re.fullmatch(r'/assets/[A-Za-z0-9-]{1,100}/transformations\?limit=100(?:&offset=[1-9][0-9]{0,3})?',path) and listing)
                   or (method == 'GET' and re.fullmatch(r'/assets/[A-Za-z0-9-]{1,100}', path))
                   or (method == 'GET' and re.fullmatch(r'/catalogue/variants/[A-Za-z0-9-]{1,100}', path))
                   or (method == 'POST' and re.fullmatch(r'/assets/[A-Za-z0-9-]{1,100}/validate', path)
                       and isinstance(body,dict) and set(body)=={'catalogueVariantId','printArea'} and body['printArea']=='default')
                   or (method == 'PATCH' and re.fullmatch(r'/orders/[A-Za-z0-9-]{1,100}/items/[A-Za-z0-9-]{1,100}', path)))
        if not allowed:
            raise ProdigiError('Only existing order reads and draft artwork edits are supported.')
        if method == 'PATCH' and self.mode != 'sandbox':
            raise ProdigiError('Live artwork updates use the companion browser; API artwork writes are blocked.')
        if method == 'PATCH' and any(os.getenv(flag, '').lower() != 'true' for flag in
                ('SPORTS_CAVE_PRODIGI_PREPARE', 'SPORTS_CAVE_PRODIGI_DRAFT_EDIT_ACCEPTED')):
            raise ProdigiError('Artwork writes are disabled pending imported-order acceptance.')
        attempts=3 if method=='GET' else 1
        for attempt in range(attempts):
            try:
                def send():
                    return self.transport.request(method, 'https://api.prodigi.com/v5' + path,
                        headers={'X-API-Key': self.key, 'Content-Type': 'application/json'},
                        json=body, timeout=(5, 20), allow_redirects=False)
                if method=='GET':
                    with _READ_SLOTS:response=send()
                else:response=send()
            except requests.RequestException:
                kind=ReadUnavailable if method=='GET' else ProdigiError
                raise kind('Prodigi did not acknowledge the request. Reconcile the same item before retrying.') from None
            if method!='GET' or response.status_code!=429 or attempt==attempts-1:break
            delay=read_retry_delay(response,attempt)
            if delay>15:break # Do not disregard a longer supplier cooldown or exceed the action deadline.
            time.sleep(delay)
        if response.status_code not in (200, 201):
            # Provider bodies can contain addresses, signed URLs and credentials.
            kind=ReadUnavailable if method=='GET' and response.status_code in (429,500,502,503,504) else ProdigiError
            error=kind(f'Prodigi returned HTTP {response.status_code}; no replacement order was created.')
            if method=='GET' and response.status_code==429:error.retry_after=read_retry_delay(response,attempt)
            raise error
        envelope = response.json()
        data = envelope.get('data')
        if listing:
            total = envelope.get('total')
            if not isinstance(data, list) or (path.startswith('/orders?') and total is not None and total > len(data)):
                raise ProdigiError('The Prodigi order lookup is incomplete or ambiguous.')
            return data
        if not isinstance(data, dict):
            raise ProdigiError('Prodigi returned an unsupported order response.')
        return data

    def order(self, order_id):
        return self.request('GET', '/orders/' + identifier(order_id))

    def release_numbered(self, order_id, receipt, auth):
        from prodigi_submission import setting
        from prodigi_submission_recovery import POLICY
        if (self.mode!='live' or not auth.get('enabled') or not auth.get('numbered_guard_since')
                or setting()!=auth or receipt.get('policy')!=POLICY or receipt.get('phase')!='posting'
                or not receipt.get('attempted_at') or receipt.get('numbered_action')!='resume'
                or not receipt.get('adopted_paused') or receipt.get('release_order')!=str(order_id)):
            raise ProdigiError('Missing verified numbered order release authority.')
        try:
            response=self.transport.request('POST','https://api.prodigi.com/v5/orders/'+identifier(order_id)+':resume',
                headers={'X-API-Key':self.key,'Content-Type':'application/json'},
                json={},timeout=(5,20),allow_redirects=False)
        except requests.RequestException:
            raise ProdigiError('Release acknowledgement uncertain. Check this order without repeating release.') from None
        if response.status_code!=200:
            raise ProdigiError(f'Prodigi release returned HTTP {response.status_code}. Check this order without resubmitting.')

    def submit(self,order_id):
        from prodigi_submission import setting
        if self.mode!='live' or not setting().get('enabled'):
            raise ProdigiError('Automatic submission has not been activated by an owner.')
        try:
            response=self.transport.request('POST','https://api.prodigi.com/v5/orders/'+identifier(order_id)+':submit',
                headers={'X-API-Key':self.key,'Content-Type':'application/json'},
                json={},timeout=(5,20),allow_redirects=False)
        except requests.RequestException:
            raise ProdigiError('Submit acknowledgement uncertain. Read back the same order; never repeat Submit.') from None
        if response.status_code not in (200,201,202):
            raise ProdigiError(f'Submit returned HTTP {response.status_code}. Review the same order without retrying Submit.')
        # Even a successful HTTP acknowledgement is not confirmed submission.
        return None

    def find(self, reference):
        return self.request('GET', '/orders?' + urlencode({'merchantReference': reference, 'limit': 100}), listing=True)

    def cancel_unpaid_duplicate(self,order_id):
        """Only the server's committed consolidation intent may call this once."""
        from prodigi_consolidation import unpaid,supported
        if self.mode!='live' or not supported():raise ProdigiError('Consolidation cancellation is not active.')
        order=self.order(order_id)
        if str(order.get('id'))!=str(order_id):raise ProdigiError('Supplier cancellation readback returned a different order.')
        unpaid(order,source=True)
        try:
            response=self.transport.request('POST','https://api.prodigi.com/v5/orders/'+identifier(order_id)+':cancel',
                headers={'X-API-Key':self.key,'Content-Type':'application/json'},json={},timeout=(5,20),allow_redirects=False)
        except requests.RequestException:
            raise ProdigiError('Cancellation acknowledgement uncertain. Read back without repeating cancellation.') from None
        if response.status_code not in (200,202):raise ProdigiError('Supplier cancellation was not acknowledged; read back the original order.')

    def assets(self):
        # Never report a missing/unique original from only the first page.
        # Bound supplier reads; an incomplete or moving library stays retryable.
        assets=[];seen=set()
        for offset in range(0,2000,100):
            page=self.request('GET','/assets?limit=100'+('&offset='+str(offset) if offset else ''),listing=True)
            for asset in page:
                asset_id=identifier(asset.get('id'))
                if asset_id in seen:
                    raise ReadUnavailable('The supplier image library changed during pagination; retry verification.')
                seen.add(asset_id)
            assets.extend(page)
            if len(page)<100:return assets
        raise ReadUnavailable('The supplier image library lookup is incomplete; review before verifying artwork.')

    def separate_numbered_item(self,order_id,item_id,body):
        """Only the durable numbered-unit workflow calls this exact draft edit.

        Only the documented quantity field is sent for proved blank items.
        A transport failure is reconciled through the committed intent, not retried.
        """
        from prodigi_consolidation import supported
        import prodigi_preparation as prep
        allowed=body=={'quantity':1} and type(body['quantity']) is int
        if self.mode!='live' or not prep.enabled() or not supported() or not allowed:
            raise ProdigiError('The exact numbered quantity edit is unavailable.')
        try:
            response=self.transport.request('PATCH','https://api.prodigi.com/v5/orders/'+identifier(order_id)+'/items/'+identifier(item_id),
                headers={'X-API-Key':self.key,'Content-Type':'application/json'},json=body,timeout=(5,20),allow_redirects=False)
        except requests.RequestException:
            raise ProdigiError('Numbered item edit acknowledgement uncertain; read back without repeating the edit.') from None
        if response.status_code!=200:raise ProdigiError('Numbered item edit was not acknowledged; read back the same draft.')

    def asset(self, asset_id):
        return self.request('GET','/assets/'+identifier(asset_id))

    def asset_transformations(self,asset_id):
        """Read the supplier's immutable transform -> original relationship."""
        rows=[];seen=set();path='/assets/'+identifier(asset_id)+'/transformations?limit=100'
        for offset in range(0,1000,100):
            page=self.request('GET',path+('&offset='+str(offset) if offset else ''),listing=True)
            for row in page:
                key=row.get('id')
                if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9~_-]{1,100}',key):
                    raise ProdigiError('The supplier transformation identity is invalid.')
                if key in seen:
                    raise ReadUnavailable('The supplier transformations changed during pagination; retry verification.')
                seen.add(key)
            rows.extend(page)
            if len(page)<100:return rows
        raise ReadUnavailable('The supplier transformation lookup is incomplete; retry verification.')

    def catalogue(self,sku):
        return self.request('GET','/catalogue/variants/'+identifier(sku))

    def validate_asset(self,asset_id,sku):
        return self.request('POST','/assets/'+identifier(asset_id)+'/validate',
            {'catalogueVariantId':identifier(sku),'printArea':'default'})

    def packing_slip(self,order_id,url):
        """Only the exact certificate capability, on an unpaid editable draft."""
        if not re.fullmatch(r'https://sports-cave-image-factory\.onrender\.com/api/prodigi-document/[A-Za-z0-9_-]{43}',url):
            raise ProdigiError('A verified certificate document is required.')
        if self.mode=='live' and (os.getenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','').lower()!='true' or
                os.getenv('SPORTS_CAVE_PRODIGI_FULL_QA_ENABLED','true').lower()!='true'):
            raise ProdigiError('Live document attachment is disabled pending sandbox acceptance.')
        order=self.order(order_id)
        if order.get('status')!='draft' or 'update' not in order.get('allowedActions',[]) or order.get('charges'):
            raise ProdigiError('Packing slips require an unpaid editable draft.')
        old=(order.get('packingSlip') or {}).get('url')
        if old and old!=url:raise ProdigiError('An existing packing slip requires preservation and review.')
        # The custom packing slip IS this unit's certificate, as in Fulfilment.
        # No item, product, customer, shipping, payment or submit field is sent.
        try:
            response=self.transport.request('PATCH','https://api.prodigi.com/v5/orders/'+identifier(order_id),
                headers={'X-API-Key':self.key,'Content-Type':'application/json'},
                json={'packingSlip':{'url':url}},timeout=(5,20),allow_redirects=False)
        except requests.RequestException:
            raise ProdigiError('Packing-slip acknowledgement uncertain. Recheck the same draft; do not upload again.') from None
        if response.status_code!=200:
            raise ProdigiError(f'Packing-slip attachment returned HTTP {response.status_code}; review this draft.')
        return response.json().get('data') or {}

    def artwork(self, order_id, item_id, url, md5):
        # No arbitrary paths or request payloads from a browser/worker.
        return self.request('PATCH', '/orders/' + identifier(order_id) + '/items/' + identifier(item_id),
            {'assets': [{'printArea': 'default', 'url': url, 'md5Hash': md5}]})
