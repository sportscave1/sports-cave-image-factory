"""Native frozen campaign dispatch. Existing worker lease owns all DB mutations.

Batch manifests live in existing server-only runtime storage. Receipts/progress
remain in crm_marketing_sends; delivery remains webhook-owned. Selected buyer
audiences receive a fresh remove-only Shopify check before batch submission.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from html import escape
import hashlib
import json
import logging
import time
from types import SimpleNamespace
from crm_logic import date,recipient_hash
from crm_resend_batch import BATCH_SIZE,BatchError,BatchTransport
from crm_resend_marketing import single_email

LOG=logging.getLogger(__name__)
MAX_ATTEMPTS=5
RETRY_WINDOW=timedelta(hours=23)  # Provider keys expire after 24 hours.
MAX_BATCHES=12
DISPATCH_SECONDS=120


def payload(common,recipient,config):
    from crm_email_size import REPRESENTATIVE_UNSUBSCRIBE,LIMIT_BYTES
    address=recipient.get('address','');url=recipient.get('unsubscribe_url','')
    from crm_tracking import public_https
    if not single_email(address) or not public_https(url) or len(url)>len(REPRESENTATIVE_UNSUBSCRIBE):raise ValueError('Invalid frozen recipient.')
    common=recipient.get('message',common)
    message={**common,'html':common['html'].replace(escape(REPRESENTATIVE_UNSUBSCRIBE,quote=True),escape(url,quote=True)),
             'text':common['text'].replace(REPRESENTATIVE_UNSUBSCRIBE,url)}
    if len(message['html'].encode('utf-8'))>LIMIT_BYTES:raise ValueError('Email size limit.')
    return {'from':config.sender,'reply_to':config.reply_to,'to':[address],
            'subject':str(message['subject']).strip(),'html':message['html'],'text':message['text'],
            'headers':dict(recipient.get('unsubscribe_headers') or {'List-Unsubscribe':'<'+url+'>'})}


def durable(state):
    return {k:v for k,v in state.items() if not k.startswith('_')}


def persist(conn,entries):
    values=[{'key':key,'value':durable(state)} for key,state in entries]
    conn.execute('''INSERT INTO crm_runtime_state(key,value)
        SELECT key,value FROM jsonb_to_recordset(%s::jsonb) AS j(key text,value jsonb)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()''',(json.dumps(values),))


def mark_submitting(conn,entries,*,reserve):
    # Each receipt retains its own batch digest, including after remove-only filtering.
    groups=[{'ids':s['recipient_ids'],'digest':s['request_hash']} for _,s in entries]
    extra="attempts=attempts+1,first_submitted_at=COALESCE(first_submitted_at,now())," if reserve else ""
    changed=conn.execute(f"""UPDATE crm_marketing_sends s SET status='SUBMITTING',request_hash=j.digest,
        {extra} lease_until=now()+interval '5 minutes',updated_at=now()
        FROM jsonb_to_recordset(%s::jsonb) AS j(ids uuid[],digest text)
        WHERE s.id=ANY(j.ids) AND s.status=%s RETURNING s.id""",
        (json.dumps(groups),'SUBMITTING' if reserve else 'PENDING')).fetchall()
    if len(changed)!=sum(len(g['ids']) for g in groups):
        raise ValueError('Frozen batch reservations changed.')


def stop_state(conn,campaign,rows,hours,at):
    return stop_state_for_ids(conn,campaign,[r['id'] for r in rows],hours,at)


def stop_state_for_ids(conn,campaign,ids,hours,at):
    """One bounded stop-state read. Pending signed consent changes fail closed."""
    return conn.execute('''SELECT s.id,s.shopify_customer_id,s.recipient_hash,s.status,s.request_hash,s.attempts,
      CASE WHEN EXISTS(SELECT 1 FROM crm_suppressions p WHERE p.active AND
        (p.recipient_hash=s.recipient_hash OR p.shopify_customer_id=s.shopify_customer_id)) THEN 'local_suppression'
      WHEN EXISTS(SELECT 1 FROM crm_webhook_events e WHERE e.related_customer_id=s.shopify_customer_id
        AND e.topic IN ('customers_email_marketing_consent/update','customers/delete','customers/redact')
        AND e.received_at>=%s) THEN 'consent_changed_after_snapshot'
      WHEN EXISTS(SELECT 1 FROM crm_marketing_sends r WHERE r.recipient_hash=s.recipient_hash
        AND r.campaign_id IS DISTINCT FROM s.campaign_id AND NOT r.test_send
        AND r.status IN ('ACCEPTED','SUBMITTING','UNCERTAIN') AND r.first_submitted_at>=%s) THEN 'smart_sending'
      ELSE '' END AS reason FROM crm_marketing_sends s WHERE s.id=ANY(%s) AND s.campaign_id=%s AND NOT s.test_send FOR UPDATE OF s''',
      (campaign['locked_at'],at-timedelta(hours=hours),ids,campaign['id'])).fetchall()


def prepare(engine,campaign,content,provider_blocked,*,first_limit=None):
    from copy import deepcopy
    from crm_shared_branding import campaign_settings,rebrand
    content=deepcopy(content)
    old=content['render_settings']
    latest=campaign_settings(engine.store,campaign['id'],old,content['document'])
    if latest!=old:
        dispatch=content['dispatch']
        dispatch['message']=rebrand(dispatch['message'],content['document'],old,latest,campaign['id'],campaign['campaign_send_id'])
        for recipient in dispatch['recipients'].values():
            if recipient.get('message'):
                recipient['message']=rebrand(recipient['message'],content['document'],old,latest,campaign['id'],campaign['campaign_send_id'])
        content['render_settings']=latest
    store=engine.store;at=engine.clock();dispatch=content['dispatch'];common=dispatch['message']
    sender=SimpleNamespace(sender=dispatch['sender'],reply_to=dispatch['reply_to'])
    prefix='campaign-batch:'+str(campaign['campaign_send_id'])+':'
    plans=[]
    limit=1 if campaign.get('unstarted') and getattr(engine,'campaign_wake',None) is not None else MAX_BATCHES
    with store.db() as conn:
        current=conn.execute('SELECT status,campaign_send_id FROM crm_campaigns WHERE id=%s FOR UPDATE',(campaign['id'],)).fetchone()
        if current['status']!='SENDING' or current['campaign_send_id']!=campaign['campaign_send_id']:return []
        existing=conn.execute('SELECT key,value FROM crm_runtime_state WHERE key LIKE %s ORDER BY (value->>\'batch_index\')::integer FOR UPDATE',(prefix+'%',)).fetchall()
        for entry in existing:
            state=entry['value']
            if state['status'] not in ('SUBMITTING','RETRY'):continue
            if (state['campaign_id']!=str(campaign['id']) or state['campaign_send_id']!=str(campaign['campaign_send_id'])
                    or entry['key']!=prefix+str(state['batch_index'])):
                raise ValueError('Frozen batch campaign changed.')
            if (state['attempt_count'] and at-date(state['request_started_at'])>=RETRY_WINDOW) or state['attempt_count']>=MAX_ATTEMPTS:
                state['status']='HELD';state['error']='retry_window_exhausted';persist(conn,[(entry['key'],state)])
                changed=conn.execute('''UPDATE crm_marketing_sends SET status='UNCERTAIN',
                    error_code='batch_retry_exhausted',lease_until=NULL,updated_at=now()
                    WHERE id=ANY(%s) AND campaign_id=%s AND status='SUBMITTING'
                      AND provider_email_id IS NULL RETURNING id''',(state['recipient_ids'],campaign['id'])).fetchall()
                if len(changed)!=len(state['recipient_ids']):raise ValueError('Batch receipt conflict.')
                continue
            if date(state.get('retry_at')) and date(state['retry_at'])>at:continue
            if len(plans)>=limit:continue
            state['_payloads']=[payload(common,r,sender) for r in state['recipients']]
            digest=hashlib.sha256(json.dumps(state['_payloads'],sort_keys=True).encode()).hexdigest()
            if digest!=state['request_hash']:raise ValueError('Frozen batch payload changed.')
            plans.append((entry['key'],state))
        # Stable order, maximum 1,200 due recipients per tick; scheduled future
        # recipients never get pulled into a currently due batch.
        capacity=(limit-len(plans))*BATCH_SIZE
        if first_limit is not None:capacity=min(capacity,first_limit)
        rows=conn.execute('''SELECT * FROM crm_marketing_sends WHERE campaign_id=%s
          AND status='PENDING' AND NOT test_send AND due_at<=now() ORDER BY due_at,recipient_hash
          FOR UPDATE SKIP LOCKED LIMIT %s''',(campaign['id'],capacity)).fetchall()
        reasons={str(r['id']):r['reason'] for r in stop_state(conn,campaign,rows,content['document']['smart_hours'],at)} if rows else {}
        jobs=[];blocked=[]
        for row in rows:
            payload_started=time.monotonic()
            reason=reasons[str(row['id'])]
            recipient=dispatch['recipients'].get(row['recipient_hash'])
            if row['recipient_hash'] in provider_blocked:reason='provider_suppression'
            try:
                if not recipient or recipient_hash(recipient['address'])!=row['recipient_hash']:raise ValueError()
                from crm_smart_catalogue import enabled as smart_enabled
                if smart_enabled(content['document']) and not recipient.get('message'):raise ValueError('Missing recipient catalogue snapshot')
                # Freeze new headers with this batch. Retrying an older manifest
                # above retains its original headers and provider payload hash.
                from crm_unsubscribe_headers import headers as unsubscribe_headers
                recipient=deepcopy(recipient)
                recipient['unsubscribe_headers']=unsubscribe_headers(engine.config,row['id'],recipient['unsubscribe_url'])
                mail=payload(common,recipient,sender)
            except (ValueError,KeyError,TypeError):reason=reason or 'invalid_frozen_payload'
            if reason:blocked.append({'id':str(row['id']),'code':reason})
            else:jobs.append((row,mail,(time.monotonic()-payload_started)*1000,recipient))
        if blocked:
            conn.execute('''UPDATE crm_marketing_sends s SET status='BLOCKED',error_code=j.code,updated_at=now()
                FROM jsonb_to_recordset(%s::jsonb) AS j(id uuid,code text) WHERE s.id=j.id''',(json.dumps(blocked),))
        offset=max((e['value']['batch_index'] for e in existing),default=-1)+1
        new=[]
        for index,start in enumerate(range(0,len(jobs),BATCH_SIZE),offset):
            group_started=time.monotonic()
            group=jobs[start:start+BATCH_SIZE];key=prefix+str(index)
            state={'campaign_id':str(campaign['id']),'campaign_send_id':str(campaign['campaign_send_id']),
                'batch_index':index,'recipient_ids':[str(r['id']) for r,_,_,_ in group],
                '_payloads':[m for _,m,_,_ in group],
                'recipients':[recipient for _,_,_,recipient in group],
                'idempotency_key':f'sports-cave/{campaign["campaign_send_id"]}/batch/{index}',
                'status':'SUBMITTING','attempt_count':0,'request_started_at':at.isoformat()}
            state['request_hash']=hashlib.sha256(json.dumps(state['_payloads'],sort_keys=True).encode()).hexdigest()
            state['_prepare_ms']=sum(ms for _,_,ms,_ in group)+(time.monotonic()-group_started)*1000
            new.append((key,state))
        if new:
            persist(conn,new)
            mark_submitting(conn,new,reserve=False)
            plans.extend(new)
    return plans


def reserve_wave(engine,wave,content,provider_blocked,pairs,just_verified):
    """Reserve at most two batches together. No API calls inside this transaction."""
    from crm_store import lock_recipients
    from crm_buyer_segments import dispatch_exclusions
    started=time.monotonic()
    doc=content['document']
    first=wave[0][1]
    expected={i:recipient_hash(m['to'][0]) for _,s in wave for i,m in zip(s['recipient_ids'],s['_payloads'])}
    size=sum(len(s['recipient_ids']) for _,s in wave)
    if len(expected)!=size or len(set(expected.values()))!=size:
        raise ValueError('Frozen recipient identities are incomplete.')
    blocked_hashes=set(provider_blocked)
    identities={}
    if doc.get('shopify_segment_ids') or doc.get('campaign_key','').startswith('sc_journal_product_'):
        # Use the complete Shopify verification only in the wave that just
        # performed it. Later waves recheck membership and profiles together.
        rows=engine.store.q('SELECT id,shopify_customer_id,recipient_hash FROM crm_marketing_sends WHERE id=ANY(%s)',(list(expected),))
        identities={str(r['id']):r['shopify_customer_id'] for r in rows}
        if identities.keys()!=expected.keys():raise ValueError('Frozen recipient identities changed.')
        recipients=[{'id':r['shopify_customer_id'],'hash':r['recipient_hash']} for r in rows]
        blocked_hashes.update(dispatch_exclusions(engine,doc,recipients,
            verified_pairs=pairs if just_verified else None))
    engine.hold_lease()
    engine.config.require_send(False)
    ready=[]
    with engine.store.db() as conn:
        campaign=conn.execute('SELECT * FROM crm_campaigns WHERE id=%s FOR UPDATE',(first['campaign_id'],)).fetchone()
        if campaign['status']!='SENDING' or str(campaign['campaign_send_id'])!=first['campaign_send_id']:return None
        # Lock in the same order as receipt commits. No stale plan may
        # resurrect a held, retried or completed manifest.
        manifests=conn.execute("""SELECT key,value->>'status' AS status,value->>'request_hash' AS digest,
            value->>'idempotency_key' AS token,(value->>'attempt_count')::integer AS attempt
            FROM crm_runtime_state WHERE key=ANY(%s) ORDER BY key FOR UPDATE""",
            ([k for k,_ in wave],)).fetchall()
        saved={r['key']:(r['status'],r['digest'],r['token'],r['attempt']) for r in manifests}
        for key,state in wave:
            if saved.get(key)!=(state['status'],state['request_hash'],state['idempotency_key'],state['attempt_count']):
                raise ValueError('Stale batch reservation.')
        lock_recipients(conn,expected.values())
        at=engine.clock()
        rows=stop_state_for_ids(conn,campaign,list(expected),doc['smart_hours'],at)
        current={str(r['id']):r for r in rows}
        if current.keys()!=expected.keys():raise ValueError('Frozen batch receipts changed.')
        for key,state in wave:
            blocked=[]
            for i in state['recipient_ids']:
                r=current[i]
                hashed=r['recipient_hash']
                if (r['status']!='SUBMITTING' or r['request_hash']!=state['request_hash']
                        or r['attempts']!=state['attempt_count'] or hashed!=expected[i]
                        or (identities and identities[i]!=r['shopify_customer_id'])):
                    raise ValueError('Frozen batch receipts changed.')
                if (r['reason'] or hashed in blocked_hashes
                        or (pairs is not None and (r['shopify_customer_id'],hashed) not in pairs)):
                    blocked.append(i)
            attempted=state['attempt_count']>0
            expired=attempted and at-date(state['request_started_at'])>=RETRY_WINDOW
            if attempted and (blocked or expired):
                state['status']='HELD'
                state['error']='retry_window_exhausted' if expired else 'stop_state_changed'
                conn.execute("""UPDATE crm_marketing_sends SET status='UNCERTAIN',error_code=%s,
                    lease_until=NULL,updated_at=now() WHERE id=ANY(%s)""",
                    ('batch_retry_exhausted' if expired else 'batch_stop_state_changed',state['recipient_ids']))
                continue
            if blocked:
                conn.execute("""UPDATE crm_marketing_sends SET status='BLOCKED',error_code='dispatch_stop_state',
                    lease_until=NULL,updated_at=now() WHERE id=ANY(%s)""",(blocked,))
                indexes=[n for n,i in enumerate(state['recipient_ids']) if i not in blocked]
                for field in ('recipient_ids','recipients','_payloads'):
                    state[field]=[state[field][n] for n in indexes]
                state['request_hash']=hashlib.sha256(json.dumps(state['_payloads'],sort_keys=True).encode()).hexdigest()
                if not indexes:
                    state['status']='BLOCKED'
                    continue
            if not attempted:state['request_started_at']=at.isoformat()
            state['attempt_count']+=1
            state['status']='SUBMITTING'
            state['last_request_started_at']=at.isoformat()
            ready.append((key,state))
        persist(conn,wave)
        if ready:mark_submitting(conn,ready,reserve=True)
    for _,state in ready:state['_claim_ms']=(time.monotonic()-started)*1000
    return ready


def submit(transport,state):
    started=time.monotonic()
    try:
        result=transport.send(state['_payloads'],state['idempotency_key'])
        return result,None,(time.monotonic()-started)*1000
    except BatchError as exc:
        return None,exc,(time.monotonic()-started)*1000


def commit_outcome(conn,key,state):
    # A delayed response must never replace the next owner's newer attempt.
    changed=conn.execute("""UPDATE crm_runtime_state SET value=%s::jsonb,updated_at=now()
        WHERE key=%s AND value->>'status'='SUBMITTING' AND value->>'attempt_count'=%s
        AND value->>'request_hash'=%s AND value->>'idempotency_key'=%s RETURNING key""",
        (json.dumps(durable(state)),key,str(state['attempt_count']),state['request_hash'],state['idempotency_key'])).fetchone()
    if not changed:raise ValueError('Stale batch outcome.')


def finish(engine,key,state,result,error,request_ms):
    at=engine.clock();started=time.monotonic();provider_ids=[]
    if error:
        known=error.category=='provider_rejected'
        state['status']='FAILED' if known else 'RETRY';state['error']=error.category
        state['retry_at']=(at+timedelta(seconds=max(error.retry_after,30*2**(state['attempt_count']-1)))).isoformat()
        state['provider_status']=error.status
    else:
        provider_ids=result['ids']
        if len(provider_ids)!=len(state['recipient_ids']) or len(set(provider_ids))!=len(provider_ids):
            raise ValueError('Incomplete batch receipts.')
        state={k:v for k,v in state.items() if k not in ('_payloads','recipients','retry_at','provider_status')}
        state.update(status='ACCEPTED',accepted_at=at.isoformat(),provider_ids=provider_ids,error='')
    receipts=[{'id':i,'provider':p} for i,p in zip(state['recipient_ids'],provider_ids or [None]*len(state['recipient_ids']))]
    # A partial write rolls back both manifest and receipts. Recovery can only
    # retry the original payload under its original provider idempotency key.
    with engine.store.db() as conn:
        commit_outcome(conn,key,state)
        status='SUBMITTING' if state['status']=='RETRY' else state['status']
        changed=conn.execute("""UPDATE crm_marketing_sends s SET status=%s,provider_email_id=j.provider,
            error_code=%s,lease_until=NULL,updated_at=now() FROM jsonb_to_recordset(%s::jsonb) AS j(id uuid,provider text)
            WHERE s.id=j.id AND s.status='SUBMITTING' AND s.campaign_id=%s AND s.request_hash=%s
              AND s.attempts=%s AND s.provider_email_id IS NULL RETURNING s.id""",
            (status,state['error'],json.dumps(receipts),state['campaign_id'],state['request_hash'],state['attempt_count'])).fetchall()
        if len(changed)!=len(receipts):raise ValueError('Batch receipt conflict.')
    db_ms=(time.monotonic()-started)*1000+state.get('_claim_ms',0)
    prep_ms=state.get('_prepare_ms',0)
    LOG.info('campaign_dispatch campaign_id=%s campaign_send_id=%s batch_index=%s batch_number=%s batch_size=%s attempt=%s payload_prepare_ms=%.1f resend_request_ms=%.1f status_code=%s retry_after=%s rate_limit_remaining=%s accepted_count=%s failed_count=%s db_write_ms=%.1f batch_total_ms=%.1f',
        state['campaign_id'],state['campaign_send_id'],state['batch_index'],state['batch_index']+1,len(state['recipient_ids']),state['attempt_count'],prep_ms,request_ms,
        error.status if error else result['status'],error.retry_after if error else result['retry_after'],
        None if error else result['remaining'],len(provider_ids),len(state['recipient_ids']) if error and state['status']=='FAILED' else 0,db_ms,prep_ms+request_ms+db_ms)


def finish_wave(engine,pending):
    failure=None
    accepted=[]
    for key,state,future in pending:
        try:
            result,error,duration=future.result()
            finish(engine,key,state,result,error,duration)
            if result:accepted.extend(result['ids'])
        except Exception as exc:
            # Still commit independent successes if a sibling lost its connection.
            if failure is None:failure=exc
    if accepted:
        try:
            from crm_workspace_store import WorkspaceRecords
            WorkspaceRecords(engine.store.connect).reconcile_events_many(accepted,early_only=True)
        except Exception:LOG.warning('campaign_dispatch event_reconciliation_deferred')
    if failure is not None:raise failure
    return len(accepted)


def dispatch(engine):
    if not engine.config.enabled:return False
    engine.config.require_send(False);engine.hold_lease();started=time.monotonic()
    campaign=engine.store.q('''SELECT c.*, fault.value AS dispatch_fault, NOT EXISTS(SELECT 1 FROM crm_marketing_sends prior
          WHERE prior.campaign_id=c.id AND prior.first_submitted_at IS NOT NULL) AS unstarted,
          NOT EXISTS(SELECT 1 FROM crm_runtime_state WHERE key='campaign-batch:'||c.campaign_send_id::text||':0') AS fresh_manifest
      FROM crm_campaigns c JOIN crm_template_versions v
      ON v.template_id=c.template_id AND v.version=c.template_version
      LEFT JOIN crm_runtime_state fault ON fault.key='campaign-dispatch-fault:'||c.campaign_send_id::text
      WHERE c.status='SENDING' AND (fault.key IS NULL OR (fault.value->>'paused'='false'
          AND (fault.value->>'retry_at')::timestamptz<=now()))
      AND v.content->'dispatch'->>'version'='1'
      AND NOT EXISTS(SELECT 1 FROM crm_runtime_state pause
          WHERE pause.value->>'campaign_send_id'=c.campaign_send_id::text
            AND starts_with(pause.key,'campaign-batch:'||c.campaign_send_id::text||':')
            AND pause.value->>'status'='RETRY' AND pause.value->>'provider_status'='429'
            AND (pause.value->>'retry_at')::timestamptz>now())
      AND c.audience_snapshot_id IS NOT NULL AND EXISTS(SELECT 1 FROM crm_marketing_sends s
        WHERE s.campaign_id=c.id AND NOT s.test_send AND s.due_at<=now()
          AND (s.status='PENDING' OR (s.status='SUBMITTING' AND EXISTS (
            SELECT 1 FROM crm_runtime_state b WHERE b.value->>'campaign_send_id'=c.campaign_send_id::text
              AND starts_with(b.key,'campaign-batch:'||c.campaign_send_id::text||':')
              AND b.value->>'status' IN ('SUBMITTING','RETRY')
              AND (b.value->>'status'='SUBMITTING' OR (b.value->>'retry_at')::timestamptz<=now())))))
      ORDER BY unstarted DESC,c.sending_started_at NULLS LAST,c.created_at,c.id LIMIT 1''',one=True)
    if not campaign:return False
    from crm_campaign_watch import defer,FAULT
    from crm_engine import WorkerStopping
    try:
        worked=dispatch_campaign(engine,campaign,started)
    except WorkerStopping:
        raise
    except Exception as exc:
        if getattr(engine,'owner',None) and hasattr(engine,'campaign_wake'):
            defer(engine,campaign,exc)
        raise
    fault=campaign.get('dispatch_fault')
    if fault:
        engine.store.q("DELETE FROM crm_runtime_state WHERE key=%s AND value->>'token'=%s",
                       (FAULT+str(campaign['campaign_send_id']),fault['token']))
    return worked


def dispatch_campaign(engine,campaign,started):
    content=engine.store.template(campaign['template_id'],campaign['template_version'])
    if not content.get('dispatch'):
        LOG.warning('campaign_dispatch campaign_id=%s frozen_delivery_missing',campaign['id'])
        raise ValueError('Missing frozen campaign delivery.')
    provider=engine.delivery()
    if not hasattr(provider,'batch_transport'):provider.batch_transport=BatchTransport(provider)
    transport=provider.batch_transport
    previous_calls=getattr(transport,'api_calls',None)
    first_limit=None
    # Preserve the journal automation's delivery path. Recover any frozen
    # manifest with a complete scan, even if the first direct lookup failed.
    if (campaign.get('unstarted') and campaign.get('fresh_manifest')
            and not content['document'].get('campaign_key','').startswith('sc_journal_')
            and getattr(engine,'campaign_wake',None) is not None and isinstance(transport,BatchTransport)):
        provider_blocked,first_limit=transport.first_window()
    else:
        provider_blocked=transport.suppressed_hashes()
    engine.hold_lease()
    # A schedule, backlog or restart may outlive queue verification. Recheck
    # eligibility before the first due wave and again after 60 seconds.
    # The frozen manifest can only lose recipients.
    verified = date(campaign.get('locked_at'))
    prepared=time.monotonic()
    plans=prepare(engine,campaign,content,provider_blocked,first_limit=first_limit)
    if first_limit is not None and plans:
        # A restart can find a larger, already frozen manifest. Never split
        # it or infer eligibility from the first page of contacts.
        if len(plans)!=1 or len(plans[0][1]['_payloads'])>first_limit:
            provider_blocked.update(transport.suppressed_hashes())
        else:
            provider_blocked.update(transport.contact_stops(plans[0][1]['_payloads']))
        engine.hold_lease()
    LOG.info('campaign_dispatch campaign_id=%s batch_prepare_ms=%.1f payload_prepare_ms=%.1f batch_count=%s',campaign['id'],(time.monotonic()-prepared)*1000,sum(s.get('_prepare_ms',0) for _,s in plans),len(plans))
    pairs=None
    shopify_reads='fresh_buyer_checks' if content['document'].get('shopify_segment_ids') else 0
    next_progress=0.
    calls=0;accepted=0
    with ThreadPoolExecutor(max_workers=2,thread_name_prefix='crm-batch') as executor:
        index=0
        while index<len(plans):
            width=min(2,max(1,transport.concurrency))
            wave=plans[index:index+width]
            just_verified=False
            if (index==0 and content.get('schedule')) or not verified or engine.clock()-verified>=timedelta(seconds=60):
                from crm_campaign_send import eligible_pairs
                from crm_campaign_store import CampaignStore
                fresh=eligible_pairs(engine.shop,CampaignStore(engine.store.connect),content['document'])
                pairs=fresh if pairs is None else pairs & fresh
                verified=engine.clock()
                just_verified=True
                shopify_reads='fresh_eligibility'
            ready=reserve_wave(engine,wave,content,provider_blocked,pairs,just_verified)
            if ready is None:break
            pending=[(key,state,executor.submit(submit,transport,state)) for key,state in ready]
            calls+=len(pending)
            accepted+=finish_wave(engine,pending)
            index+=len(wave)
            retry=any(state.get('status')=='RETRY' for _,state in wave)
            wake=getattr(engine,'campaign_wake',None)
            yielding=time.monotonic()-started>=DISPATCH_SECONDS or (wake and wake.is_set())
            if index<len(plans) and not retry and not yielding and time.monotonic()<next_progress:
                continue
            # Diagnostics read committed counts at UI polling cadence and on exit.
            next_progress=time.monotonic()+2.5
            try:
                from crm_campaign_progress import read_progress
                progress=read_progress(engine.store,[campaign['id']])[str(campaign['id'])]
                LOG.info('campaign_progress campaign_id=%s send_id=%s job_status=%s total=%s processed=%s submitted=%s skipped=%s failed=%s held=%s worker_started_at=%s last_progress_at=%s completed_at=%s provider_batches=%s',
                    campaign['id'],campaign['campaign_send_id'],progress['status'],progress['total'],progress['processed'],progress['submitted'],progress['skipped'],progress['failed'],progress['held'],progress.get('worker_started_at'),progress.get('last_progress_at'),progress.get('sent_at'),index)
            except Exception as exc:
                LOG.warning('campaign_progress read_failure=%s',type(exc).__name__)
            if retry:break
            # Yield only after every in-flight request has a persisted outcome.
            # Unattempted manifests keep their original payloads and keys. The
            # next lease owner repeats stop checks before any provider call.
            if index<len(plans) and yielding:
                LOG.info('campaign_dispatch_yield completed_batches=%s remaining=%s',index,len(plans)-index)
                break
    elapsed=time.monotonic()-started
    total_calls=transport.api_calls-previous_calls if previous_calls is not None else calls
    LOG.info('campaign_dispatch campaign_send_id=%s recipient_total=%s total_batches=%s total_resend_calls=%s batch_email_calls=%s individual_email_calls=0 shopify_calls_during_dispatch=%s accepted_count=%s total_dispatch_ms=%.1f emails_per_second=%.2f',campaign['campaign_send_id'],campaign['final_recipient_count'],len(plans),total_calls,calls,shopify_reads,accepted,elapsed*1000,accepted/max(elapsed,.001))
    return bool(plans)
