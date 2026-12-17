"""Durable admission and checkpoints for API artwork on existing orders."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import secrets
from threading import Event,Thread,Lock

import prodigi_preparation as prep
import prodigi_api_artwork as api

SETTING='orders_api_artwork:v1'
LOCK=19721148
LEASE_SECONDS=180
_gate=Lock()


def retry_delay(error,failures):
    """Bound local backoff and respect the supplier's longer Retry-After."""
    import math
    delay=min(900,30*2**min(max(failures-1,0),5))
    try:
        supplier=float(getattr(error,'retry_after',0))
        if math.isfinite(supplier) and supplier>0:delay=max(delay,supplier)
    except (TypeError,ValueError,OverflowError):pass
    return delay


def setting(cur=None):
    if cur is None:
        with prep.connect() as conn,conn.cursor() as q:return setting(q)
    cur.execute('SELECT key,value FROM app_settings WHERE key=%s',(SETTING,))
    row=cur.fetchone();return row['value'] if row else {}


def routed(value,cur=None):
    if value.get('api_artwork',{}).get('browser_fallback',{}).get('policy')==api.FALLBACK_POLICY:return False
    if value.get('api_artwork'):return True
    if value.get('snapshot',{}).get('source_kind')=='framed_certificate':return False
    config=setting(cur)
    return bool(config.get('enabled') or config.get('canary_allocation')==value.get('allocation_id'))


def start_canary(user,allocation_id):
    """Explicit owner action; reset preserves the existing item and source."""
    prep.require_user(user);aid=int(allocation_id);old=prep.read(aid)
    if not old or not old.get('order_id') or old.get('submission') or old.get('hidden'):
        raise ValueError('Choose an existing unsubmitted Shopify order allocation.')
    from prodigi_reset import reset_order
    # Reserve routing before Reset so a concurrent desktop cannot claim it.
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        current=setting(q)
        if current.get('canary_allocation') and not current.get('accepted_at'):
            if current['canary_allocation']==aid:return current
            raise ValueError('The existing API proof must finish before another is started.')
        config=dict(canary_allocation=aid,actor=str(user['id']),started_at=prep.now(),enabled=False,
            activate_after_qa=True,order_id=old['order_id'],policy=api.POLICY)
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
            (SETTING,json.dumps(config)))
    try:reset_order(user,aid)
    except Exception:
        with prep.connect() as conn,conn.cursor() as q:
            q.execute('DELETE FROM app_settings WHERE key=%s AND value=%s::jsonb',(SETTING,json.dumps(config)))
        raise
    return config


def activate_after_proof():
    with prep.connect() as conn,conn.cursor() as q:
        config=setting(q)
        if not config.get('canary_allocation') or config.get('enabled'):return
        q.execute('SELECT value FROM app_settings WHERE key=%s',(prep.PREFIX+str(config['canary_allocation']),))
        row=q.fetchone();value=row['value'] if row else {}
        receipt=value.get('api_artwork') or {}
        if receipt.get('phase')!='verified' or receipt.get('policy')!=api.POLICY:return
        updated={**config,'accepted_at':receipt['verified_at'],'verified_source_sha256':receipt['source_sha256']}
        if config.get('activate_after_qa') and (value.get('dashboard_qa') or {}).get('verified') is True:
            updated.update(enabled=True,enabled_at=prep.now())
        if updated==config:return
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s AND value=%s::jsonb',
            (json.dumps(updated),SETTING,json.dumps(config)))


def recheck(user,allocation_id):
    """Owner resumes the same fenced operation; no checkpoint is discarded."""
    prep.require_user(user)
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(prep.PREFIX+str(int(allocation_id)),))
        row=q.fetchone();value=row['value'] if row else {};before=deepcopy(value)
        if not value.get('api_artwork') or value.get('submission') or value.get('hidden'):
            raise ValueError('There is no unresolved API operation to recheck.')
        if value['api_artwork'].get('phase')=='verified':
            if (value.get('dashboard_qa') or {}).get('started'):
                raise ValueError('Order-level QA is in progress; reconcile it before requesting another pass.')
            value.pop('dashboard_qa',None);value.pop('last_failure',None)
            value.update(status='Awaiting dashboard QA',message='Original API artwork is verified. Rechecking its print and order QA.')
            if not prep.save(q,value,expected=before):raise ValueError('QA advanced; refresh its status.')
            return value
        value['api_artwork']['retry_at']=prep.now()
        value.update(status='API artwork waiting',message='Resuming verification of the same API artwork operation.')
        if not prep.save(q,value,expected=before):raise ValueError('The API operation advanced; refresh its status.')
    kick();return value


def tick(*,draft_key=None):
    if not prep.enabled():return False
    activate_after_proof()
    with prep.connect() as conn,conn.cursor() as q:
        # Product claims commit under this lock too. Reserve/check both sides
        # atomically; do not select a sibling while API verification is pending.
        q.execute('SELECT pg_advisory_xact_lock(%s)',(__import__('prodigi_browser').LOCK,))
        q.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        config=setting(q)
        if not (config.get('enabled') or config.get('canary_allocation')):return False
        # Apply an exact wake-up before the general queue limit. A busy
        # backlog must not hide the item whose selection just committed.
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND (%s::text IS NULL OR key=%s)
            AND NOT value ? 'submission' AND NOT COALESCE((value->>'hidden')::boolean,false)
            AND (value->>'status'='Awaiting browser upload'
              OR (value->>'status'='Needs review'
                  AND value->>'message'='Supplier artwork update rejected (HTTP 409).'
                  AND value->'last_failure'->>'code'='api.artwork.ProdigiError'
                  AND value->'api_artwork'->>'phase'='patch_intent'
                  AND (value->'api_artwork'->>'attempts'='1'
                       OR value->'api_artwork'->'browser_fallback'->>'policy'='verified-api-original-browser-attach-v1'))
              OR (value->>'status'='Needs review'
                  AND value->>'message'='API artwork updates require an editable draft; existing supplier holds are preserved.'
                  AND value->'last_failure'->>'code'='api.artwork.ValueError'
                  AND NOT value->'api_artwork' ? 'phase'
                  AND ((value->'api_artwork') - 'recoveries' - 'retry_at')='{}'::jsonb)
              OR (value->>'status'='Needs review' AND NOT value ? 'browser' AND NOT value ? 'api_artwork' AND value ? 'reset_authorisation')
              OR value->>'status' IN ('API artwork uploading','API artwork waiting')
                OR (value->>'status'='Needs review'
                  AND value->>'message'='The API artwork source or draft business details changed.'
                  AND value->'api_artwork'->>'policy'='existing-draft-original-v1'
                  AND value->'api_artwork'->>'phase' IN ('prepared','ingest_intent','patch_intent'))
                OR (value->>'status'='Needs review'
                  AND value->>'message' IN ('Supplier artwork does not match the exact archived numbered JPG.','Supplier artwork bytes differ from this numbered JPG.')
                  AND value->'api_artwork'->>'policy'='existing-draft-original-v1'
                  AND value->'api_artwork'->>'phase'='ingest_intent'
                  AND value->'api_artwork' ? 'asset_id'
                  AND COALESCE((value->'api_artwork'->>'attempts')::int,0)=0
                  AND NOT value->'api_artwork' ? 'original_read_recovery_policy')
                OR (value->>'status'='Queued' AND value->>'allocation_id'=%s
                AND COALESCE(value->>'order_id','')<>'' AND COALESCE(value->>'item_id','')<>''))
            AND NOT value ? 'browser' AND NOT COALESCE((value->>'write_intent')::boolean,false)
            AND (NOT COALESCE((value->'api_artwork') ? 'browser_fallback',false)
                 OR (value->>'status'='Needs review'
                     AND value->>'message'='Supplier artwork update rejected (HTTP 409).'
                     AND value->'api_artwork'->>'phase'='patch_intent'))
            AND COALESCE((value->'api_artwork'->>'retry_at')::timestamptz,'epoch')<=now()
            ORDER BY updated_at LIMIT 20""",(draft_key,draft_key,str(config.get('canary_allocation',''))))
        candidates=q.fetchall();chosen=None
        for row in candidates:
            if draft_key is not None and row['key']!=draft_key:continue
            value=row['value']
            from prodigi_units import pending_root,awaiting_units
            if pending_root(q,value) or awaiting_units(q,value):continue
            if not (config.get('enabled') or config.get('canary_allocation')==value['allocation_id'] or value.get('api_artwork')):continue
            if value.get('snapshot',{}).get('source_kind')=='framed_certificate':continue
            q.execute("""SELECT 1 FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
                AND key<>%s AND value->>'order_id'=%s AND value ? 'product_browser'
                AND NOT COALESCE((value->'product_browser'->>'verified')::boolean,false)
                AND NOT COALESCE((value->>'hidden')::boolean,false) LIMIT 1""",(row['key'],str(value['order_id'])))
            if q.fetchone():continue
            q.execute("""SELECT 1 FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
                AND value->>'order_id'=%s AND value->>'status'='Checking dashboard QA'
                AND NOT COALESCE((value->'dashboard_qa'->>'verified')::boolean,false)
                AND NOT COALESCE((value->>'hidden')::boolean,false) LIMIT 1""",(str(value['order_id']),))
            if q.fetchone():continue
            lease_key='orders_api_artwork_lease:'+str(value['order_id'])
            q.execute('SELECT value FROM app_settings WHERE key=%s',(lease_key,));lease=q.fetchone()
            if lease and datetime.fromisoformat(lease['value']['until'])>datetime.now(timezone.utc):continue
            owner=secrets.token_hex(16)
            lease=dict(owner=owner,until=(datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat())
            q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
                (lease_key,json.dumps(lease)))
            expected=deepcopy(value)
            if value.get('status')=='Needs review' and value.get('api_artwork'):
                if value.get('message')=='The API artwork source or draft business details changed.':
                    value['api_artwork']['business_recovery_policy']='verified-sibling-products-v1'
                elif value['api_artwork'].get('phase'):
                    value['api_artwork']['original_read_recovery_policy']='same-asset-read-v1'
                else:
                    value['api_artwork']['edit_window_recovery_policy']='shared-editable-order-v1'
            value.update(status='API artwork uploading',message='Preparing the retained original through the supplier API.')
            if not prep.save(q,value,expected=expected):continue
            chosen=(row['key'],value,lease_key,owner);break
    if not chosen:return False
    key,value,lease_key,owner=chosen;expected=deepcopy(value)
    stop=Event();lost=Event()
    def heartbeat():
        while not stop.wait(30):
            try:
                with prep.connect() as conn,conn.cursor() as q:
                    q.execute("UPDATE app_settings SET value=jsonb_set(value,'{until}',to_jsonb(%s::text)),updated_at=now() WHERE key=%s AND value->>'owner'=%s AND (value->>'until')::timestamptz>now() RETURNING key",
                        ((datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat(),lease_key,owner))
                    if not q.fetchone():lost.set();return
            except Exception:lost.set();return
    keeper=Thread(target=heartbeat,daemon=True,name='api-artwork-lease');keeper.start()
    def persist(current):
        nonlocal expected
        if lost.is_set():raise prep.PreparationChanged('The API artwork heartbeat was lost; reconcile the checkpoint.')
        with prep.connect() as conn,conn.cursor() as q:
            q.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
            q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(lease_key,));owned=q.fetchone()
            if not owned or owned['value'].get('owner')!=owner or datetime.fromisoformat(owned['value']['until'])<=datetime.now(timezone.utc):
                raise prep.PreparationChanged('The API artwork execution lease changed.')
            if not prep.save(q,current,expected=expected):raise prep.PreparationChanged('The artwork operation changed during verification.')
            expected=deepcopy(current)
            q.execute('UPDATE app_settings SET value=jsonb_set(value,\'{until}\',to_jsonb(%s::text)),updated_at=now() WHERE key=%s',
                ((datetime.now(timezone.utc)+timedelta(seconds=LEASE_SECONDS)).isoformat(),lease_key))
    try:
        api.run(value,api.Adapter(),prep.resolve,__import__('prodigi_artwork').issue,persist)
        activate_after_proof()
        return True
    except prep.PreparationChanged:return False
    except Exception as error:
        import psycopg
        transient=isinstance(error,(api.ReadUnavailable,__import__('requests').RequestException,psycopg.OperationalError,psycopg.InterfaceError)) or getattr(error,'sqlstate',None) in ('40001','40P01','55P03','57014')
        receipt=value.setdefault('api_artwork',{})
        attempts=receipt.get('recoveries',0)+1
        receipt.update(recoveries=attempts,retry_at=(datetime.now(timezone.utc)+timedelta(seconds=retry_delay(error,attempts))).isoformat())
        value.update(status='API artwork waiting' if transient else 'Needs review',
            message=str(error) if isinstance(error,ValueError) else 'API artwork verification deferred; the existing order is preserved.')
        prep.record_failure(value,'api.artwork',value['message'],type(error).__name__)
        try:persist(value)
        except prep.PreparationChanged:pass
        return False
    finally:
        stop.set();keeper.join(timeout=1)
        with prep.connect() as conn,conn.cursor() as q:
            q.execute("DELETE FROM app_settings WHERE key=%s AND value->>'owner'=%s",(lease_key,owner))


def kick(*,draft_key=None):
    """Independent of long legacy recovery scans; SQL still owns each lease."""
    if not prep.enabled() or not _gate.acquire(blocking=False):return False
    def run():
        try:tick() if draft_key is None else tick(draft_key=draft_key)
        except Exception as error:
            __import__('logging').getLogger(__name__).warning('API artwork scheduler deferred kind=%s',type(error).__name__)
        finally:_gate.release()
    try:Thread(target=run,daemon=True,name='orders-api-artwork').start()
    except Exception:
        _gate.release();raise
    return True


def controls(user):
    import streamlit as st
    with st.expander('API artwork reliability upgrade'):
        config=setting()
        if config.get('enabled'):st.success('API artwork uploads enabled after imported-order proof and QA.')
        elif config.get('canary_allocation'):st.info('Existing-order API proof queued · allocation '+str(config['canary_allocation']))
        if config.get('canary_allocation'):
            canary=prep.read(config['canary_allocation']) or {}
            if canary.get('api_artwork') and not (canary.get('dashboard_qa') or {}).get('verified'):
                if canary.get('status')=='Needs review':st.warning(canary.get('message','API artwork verification needs review.'))
                if st.button('Recheck saved API operation',key='orders-api-proof-recheck'):
                    recheck(user,config['canary_allocation']);st.rerun()
        st.caption('Proves the exact numbered JPG on an existing unpaid Shopify draft, then enables API uploads after its QA passes. Existing submission safeguards remain active.')
        aid=st.number_input('Existing allocation for API proof',min_value=1,step=1,key='orders-api-proof-allocation')
        if st.button('Prove existing order and enable API uploads',key='orders-api-proof-start',disabled=bool(config.get('canary_allocation'))):
            try:start_canary(user,aid)
            except ValueError as error:st.error(str(error))
            else:st.rerun()
