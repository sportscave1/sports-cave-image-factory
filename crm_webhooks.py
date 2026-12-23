"""Minimal CRM webhook processing. Never persists raw Shopify/Resend payloads."""
import hashlib
import json
import re
import uuid
from crm_logic import date,now,email,recipient_hash
from crm_shopify import gid

SHOPIFY_TOPICS={
 'customers/create':'CUSTOMERS_CREATE','customers/update':'CUSTOMERS_UPDATE','customers/delete':'CUSTOMERS_DELETE',
 'customers_email_marketing_consent/update':'CUSTOMERS_EMAIL_MARKETING_CONSENT_UPDATE',
 'segments/create':'SEGMENTS_CREATE','segments/update':'SEGMENTS_UPDATE','segments/delete':'SEGMENTS_DELETE',
 'orders/create':'ORDERS_CREATE','orders/updated':'ORDERS_UPDATED','orders/paid':'ORDERS_PAID','orders/fulfilled':'ORDERS_FULFILLED','orders/cancelled':'ORDERS_CANCELLED',
 'checkouts/create':'CHECKOUTS_CREATE','checkouts/update':'CHECKOUTS_UPDATE','checkouts/delete':'CHECKOUTS_DELETE',
}
# The existing paid fulfillment endpoint forwards its signed event to this ledger.

def receive_shopify(store,topic,event_id,payload,occurred_at,shop_domain=None):
    if topic not in SHOPIFY_TOPICS and topic!='customers/redact':raise ValueError('Unsupported CRM topic.')
    if not isinstance(event_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,200}',event_id):raise ValueError('Missing webhook identity.')
    from crm_shopify_automation_events import facts,persist
    import os
    shop=shop_domain or os.getenv('SHOPIFY_STORE_DOMAIN','')
    at=date(occurred_at) or now()
    normalized=facts(topic,payload,shop,at)
    if topic.startswith('checkouts/'):
        # API 2026-04 supplies token, not id. Never synthesize an Admin GID.
        customer_id=gid((payload.get('customer') or {}).get('id'))
        # Minimal signed contact facts go only to the private checkout cache,
        # not the event inbox. They confer neither consent nor recovery.
        from crm_checkout_identity import identity
        def address(value):
            value=value or {}
            return {'name':value.get('name'),'firstName':value.get('first_name'),
                    'lastName':value.get('last_name'),'countryCodeV2':value.get('country_code')}
        customer=payload.get('customer') or {}
        display=identity({'email':payload.get('email'),'customer':{
            'firstName':customer.get('first_name'),'lastName':customer.get('last_name'),
            'email':customer.get('email')},'shippingAddress':address(payload.get('shipping_address')),
            'billingAddress':address(payload.get('billing_address'))})
        return persist(store,event_id,topic,'checkout:'+normalized['checkout_key'],customer_id,at,normalized,display=display)
    kind='Segment' if topic.startswith('segments/') else 'Customer' if topic.startswith('customers') else 'Order'
    value=(payload.get('customer_id') if topic=='customers_email_marketing_consent/update' else payload.get('id')) or (payload.get('customer') or {}).get('id')
    customer_id=gid(value) if kind=='Customer' else gid((payload.get('customer') or {}).get('id'))
    object_id=gid(value,kind)
    if not object_id:raise ValueError('Missing Shopify object identity.')
    if topic=='customers_email_marketing_consent/update' or topic.startswith('orders/') or normalized.get('checkout_key'):
        return persist(store,event_id,topic,object_id,customer_id,at,normalized)
    return store.webhook('shopify',event_id,topic,object_id,customer_id,at,normalized=normalized)

def resend_event(event_id,payload):
    """Normalize a verified callback before admission. Retain no raw body or address."""
    if not isinstance(event_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,200}',event_id) or not isinstance(payload,dict):raise ValueError('Invalid event envelope.')
    event_type=payload.get('type','');data=payload.get('data')
    allowed={'email.sent','email.delivered','email.delivery_delayed','email.opened','email.clicked','email.bounced','email.complained','email.failed','email.suppressed','email.scheduled'}
    if event_type not in allowed:return False
    if not isinstance(data,dict):raise ValueError('Invalid event data.')
    try:provider_id=str(uuid.UUID(data.get('email_id','')))
    except (ValueError,TypeError,AttributeError):raise ValueError('Invalid provider ID.') from None
    occurred=date(payload.get('created_at'))
    if not occurred:raise ValueError('Invalid event timestamp.')
    bounce=data.get('bounce') or {}
    if not isinstance(bounce,dict):raise ValueError('Invalid bounce metadata.')
    hard=event_type=='email.bounced' and bounce.get('type')=='Permanent'
    from crm_tracking import event_link
    click=data.get('click') or {}
    clicked_url=event_link(click.get('link')) if isinstance(click,dict) and event_type=='email.clicked' else None
    return dict(event_id=event_id,provider_id=provider_id,event_type=event_type,
                occurred_at=occurred.isoformat(),hard_bounce=hard,clicked_url=clicked_url)


def queue_resend_batch(store,events):
    """Commit both ledger and queue rows before any HTTP acknowledgment."""
    from crm_workspace_store import WorkspaceRecords
    records=WorkspaceRecords(store.connect)
    with records.db() as conn:
        inserted=conn.execute("""
            INSERT INTO crm_delivery_events(event_id,provider_id,event_type,occurred_at,hard_bounce,clicked_url)
            SELECT event_id,provider_id,event_type,occurred_at,hard_bounce,clicked_url
            FROM jsonb_to_recordset(%s::jsonb) AS batch(event_id text,provider_id text,event_type text,
                occurred_at timestamptz,hard_bounce boolean,clicked_url text)
            ORDER BY event_id ON CONFLICT DO NOTHING RETURNING event_id
        """,(json.dumps(events),)).fetchall()
        conn.execute("""INSERT INTO crm_webhook_events(provider,event_id,topic,object_id,occurred_at)
            SELECT 'resend',event_id,event_type,provider_id,occurred_at FROM crm_delivery_events
            WHERE event_id=ANY(%s) ORDER BY event_id ON CONFLICT DO NOTHING""",
            ([row['event_id'] for row in events],))
    return len(inserted)


def receive_resend(store,event_id,payload,*,defer=False):
    from crm_workspace_store import WorkspaceRecords
    event=resend_event(event_id,payload)
    if not event:return False
    if defer:return bool(queue_resend_batch(store,[event]))
    records=WorkspaceRecords(store.connect)
    provider_id=event['provider_id']
    values=(event_id,provider_id,event['event_type'],event['occurred_at'],event['hard_bounce'],event['clicked_url'])
    result=records.q('INSERT INTO crm_delivery_events(event_id,provider_id,event_type,occurred_at,hard_bounce,clicked_url) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id',values,True)
    # Store minimal unmatched events for race recovery. They cannot count as CRM
    # delivery or suppress anyone until a locally stored provider receipt matches.
    records.reconcile_events(provider_id)
    return bool(result)


def forward_paid_order(payload,event_id,occurred_at):
    """Reuse the existing paid endpoint; fulfillment success is independent of CRM."""
    try:
        from crm_store import Store
        receive_shopify(Store(),'orders/paid',event_id,payload,occurred_at)
    except Exception:
        import logging
        logging.getLogger(__name__).warning('crm_paid_event_delayed; bounded reconciliation will retry')

def unsubscribe(store,config,token,shop=None):
    send_id=config.verify_token(token)
    if not send_id:raise ValueError('Invalid unsubscribe link.')
    row=store.receipt(send_id)
    if not row or not row.get('recipient_hash') or row.get('test_send'):raise ValueError('Invalid unsubscribe link.')
    # Suppress immediately, even during Shopify outages. The worker resolves the
    # original delivery address from Resend only when provider synchronization needs it.
    store.record_unsubscribe(dict(row,id=send_id))
    from crm_consent_sync import reconcile_opt_out
    # Client configuration can fail too. It must never precede the local commit.
    reconcile_opt_out(store,row['recipient_hash'],shop,approved=True)
    return True
