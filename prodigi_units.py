"""Separate an imported quantity line into one blank supplier item per edition.

The existing paired Add product operation supplies blank items. The only API
edit is the original line's quantity. Supplier-assigned references stay unchanged
and are pinned in the per-edition binding. Every edit
has a committed one-use intent and independent readback; artwork/editor fields
are never sent. An uncertain Add or PATCH is only read back, never repeated.
"""
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
import json,secrets

import prodigi_preparation as prep
import prodigi_browser as browser
from prodigi_client import ReadUnavailable
import prodigi_stage as stages

POLICY='separate-numbered-units-v1'
PHASE='Separating numbered copies'
MAX_ITEMS=100  # Whole-order dashboard QA and companion plan capacity.


class UnitStage(stages.Stage):
    """Short planning reads; all structural receipts commit under all write locks."""
    def execute(self,sql,params=()):
        from prodigi_consolidation import connection
        statement=sql.lstrip()
        if statement.startswith('INSERT INTO app_settings(key,value,updated_at)'):
            key,payload=params
            if not key.startswith(('prodigi_merge:','prodigi_prepare:')):
                raise ValueError('Unsupported numbered repair write.')
            self.execute('SELECT key,value FROM app_settings WHERE key=%s',(key,))
            self.pending[key]=json.loads(payload)
            self.rows=[]
            return
        if not statement.upper().startswith('SELECT ') or not any('FROM '+table in sql for table in ('app_settings','edition_orders')):
            raise ValueError('Unsupported numbered repair planning read.')
        with connection(prep.connect) as c,c.cursor() as q:
            q.execute(sql,params);rows=q.fetchall()
        self.observations.append((sql,params,deepcopy(rows)))
        self.rows=deepcopy(rows)

    def commit(self):
        if not self.pending:return
        from prodigi_consolidation import connection,LOCK,save_job
        with connection(prep.connect) as c,c.cursor() as q:
            for lock in (LOCK,prep.LOCK,browser.LOCK):
                q.execute('SELECT pg_try_advisory_xact_lock(%s) AS acquired',(lock,))
                if not q.fetchone()['acquired']:raise stages.Changed('Numbered repair is waiting for another writer.')
            keys=sorted(set(self.pending)|{r['key'] for _,_,rows in self.observations for r in rows if 'key' in r})
            q.execute('SELECT key FROM app_settings WHERE key=ANY(%s) ORDER BY key FOR UPDATE NOWAIT',(keys,));q.fetchall()
            for sql,params,before in self.observations:
                q.execute(sql,params)
                if q.fetchall()!=before:raise stages.Changed('Numbered repair changed during its independent checks.')
            for key,value in self.pending.items():save_job(q,key,value)


@contextmanager
def edit():
    from prodigi_consolidation import LOCK
    q=UnitStage(LOCK)
    # Owner activation and capability must survive the external checks too.
    q.execute('SELECT key,value FROM app_settings WHERE key=%s',('orders_submit_after_qa',))
    q.execute("SELECT key,value->>'policy' AS policy FROM app_settings WHERE key='orders_merge_capability' AND updated_at>now()-interval '15 minutes'")
    yield q
    q.commit()


def pending_root(q,value):
    if not value.get('order_id') or value.get('environment')=='sandbox':return False
    q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
        AND value->>'kind'='unit-split' AND value->>'order_id'=%s
        AND value->>'phase'<>'Complete' LIMIT 1""",(value['order_id'],))
    return bool(q.fetchone())


def require_available(q,value):
    if pending_root(q,value):raise ValueError('Numbered copies are being separated; this supplier order is not accepting another write yet.')


def awaiting_units(q,value):
    """Give unresolved imported quantity lines priority before another claim."""
    if not value.get('order_id') or value.get('environment')=='sandbox':return False
    q.execute("""SELECT candidate.key FROM app_settings AS candidate
        WHERE candidate.key LIKE 'prodigi_prepare:%%' AND candidate.value->>'order_id'=%s
        AND candidate.value->>'status' IN ('Needs review','Queued')
        AND candidate.value->'snapshot'->'identity'->>'ordinal'='1'
        AND NOT candidate.value ? 'unit_split' AND NOT candidate.value ? 'consolidation_binding'
        AND EXISTS (SELECT 1 FROM app_settings AS copy WHERE copy.key LIKE 'prodigi_prepare:%%'
            AND copy.value->'snapshot'->'identity'->>'order_id'=candidate.value->'snapshot'->'identity'->>'order_id'
            AND copy.value->'snapshot'->'identity'->>'line_id'=candidate.value->'snapshot'->'identity'->>'line_id'
            AND copy.value->'snapshot'->'identity'->>'ordinal'<>'1') LIMIT 1""",(value['order_id'],))
    return bool(q.fetchone())


def same(before,after):
    from prodigi_reset import same_reset_business
    left,right=deepcopy(before),deepcopy(after)
    for value in (left,right):
        for item in value.get('items',[]):
            for asset in item.get('assets') or []:asset.pop('status',None)
    return same_reset_business(left,right)


def ready(order):
    # Quantity/reference edits are documented only for draft orders.
    if order.get('status')!='draft' or not prep.editable_order(order):
        raise ValueError('Separating copies requires an unpaid editable supplier draft.')


def source_group(values,resolver):
    if not 2<=len(values)<=MAX_ITEMS:raise ValueError('Numbered copy count is unsupported.')
    identities=[]
    for value in values:
        from inbox_companion import submission_guard
        submission_guard(value)
        snap=resolver(value['allocation_id'])
        if not prep.source_matches(value,snap):raise ValueError('A numbered source changed before separating copies.')
        identity=snap['identity'];identities.append(identity)
        if any(value.get(k) for k in ('browser','product_browser','write_intent','document_write_intent','submission','hidden','merge_pending','reset_authorisation')):
            raise ValueError('A numbered copy already has a supplier operation; preserve it for review.')
    origin=lambda i:(str(i['order_id']).rsplit('/',1)[-1],str(i['line_id']).rsplit('/',1)[-1])
    if (len({origin(i) for i in identities})!=1 or [i['ordinal'] for i in identities]!=list(range(1,len(values)+1))
            or any(type(i['ordinal']) is not int for i in identities)):
        raise ValueError('Every original line ordinal must have exactly one numbered allocation.')
    if len({v['allocation_id'] for v in values})!=len(values) or len({prep.digest(v['snapshot']['mapping']) for v in values})!=1:
        raise ValueError('Numbered copies have ambiguous allocations or product mappings.')


def guard(values,order,item,resolver):
    ready(order);source_group(values,resolver)
    count=len(values)
    quantities=[i.get('quantity') for i in order['items']]
    if any(type(q) is not int or q<1 for q in quantities):
        raise ValueError('Every supplier quantity must be known before separating copies.')
    if sum(quantities)>MAX_ITEMS:
        raise ValueError('The expanded order exceeds whole-order QA capacity.')
    if type(item.get('quantity')) is not int or item['quantity']!=count or browser.has_existing_artwork(item):
        raise ValueError('The grouped quantity or empty artwork slots do not match every numbered copy.')
    view=deepcopy(order)
    view_item=next(i for i in view['items'] if str(i['id'])==str(item['id']))
    view_item['quantity']=1
    from prodigi_qa import address_matches
    for value in values:
        snap=value['snapshot']
        prep.validate_order(view,snap,order['id'],item['id'],allow_unselected=True)
        if not address_matches(snap.get('recipient'),order.get('recipient')):
            raise ValueError('The supplier address differs from the original numbered order.')


def allocation_ids(q,value):
    identity=value['snapshot']['identity']
    q.execute('''SELECT id FROM edition_orders WHERE allocation_valid IS TRUE
        AND shopify_order_id=ANY(%s) AND shopify_line_item_id=ANY(%s) ORDER BY unit_ordinal''',
        (list({str(identity['order_id']),str(identity['order_id']).rsplit('/',1)[-1],
            'gid://shopify/Order/'+str(identity['order_id']).rsplit('/',1)[-1]}),
         list({str(identity['line_id']),str(identity['line_id']).rsplit('/',1)[-1],
            'gid://shopify/LineItem/'+str(identity['line_id']).rsplit('/',1)[-1]})))
    return [r['id'] for r in q.fetchall()]


def save(q,key,job):
    from prodigi_consolidation import save_job
    job.pop('next_check_at',None)
    job['read_failures']=0
    save_job(q,key,job)


def defer_read(q,key,job):
    """Retain every intent, rotate this dependency and leave other roots ready."""
    from prodigi_consolidation import save_job
    count=min(6,job.get('read_failures',0)+1)
    job.update(read_failures=count,next_check_at=(datetime.now(timezone.utc)+
        timedelta(seconds=min(300,15*2**(count-1)))).isoformat(),last_read_failure=dict(at=prep.now(),code='SupplierReadUnavailable'))
    save_job(q,key,job)


def values(q,job):
    q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s) ORDER BY key',
        ([prep.PREFIX+str(i) for i in job['unit_ids']],))
    rows=[r['value'] for r in q.fetchall()]
    if {v['allocation_id'] for v in rows}!=set(job['unit_ids']):raise ValueError('A numbered allocation is unavailable.')
    from inbox_companion import FLAG,order_identity
    q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s) ORDER BY key',
        ([FLAG+order_identity(v['snapshot']['identity']['order_id']) for v in rows],))
    q.fetchall()
    return sorted(rows,key=lambda v:job['unit_ids'].index(v['allocation_id']))


def active_sources(q,job,provider,resolver):
    units=values(q,job);source_group(units,resolver)
    order=provider.order(job['order_id']);ready(order)
    if not same(job['current'],browser.business(order,'')):
        raise ValueError('The supplier draft changed while separating copies.')
    q.execute('SELECT 1 FROM app_settings WHERE key=%s',('prodigi_submit_order:'+job['order_id'],))
    if q.fetchone():raise ValueError('Supplier submission already has an intent; separating copies stopped.')
    return units,order


def stop(q,key,job,message):
    job.update(phase='Needs review',message=message);save(q,key,job)
    failure=(job.get('add') or {}).get('failure') or {}
    if failure:
        reason='Timed out' if failure.get('timeout') else 'Stopped'
        message=f"{reason} at {failure['step']}. {message}"
    for value in values(q,job):
        value.update(status='Needs review',message='Separating numbered copies stopped: '+message)
        prep.record_failure(value,'unit_split',value['message']);prep.save(q,value)


@stages.stale_result(None)
def admit(*,cloud=None):
    from prodigi_consolidation import supported
    if not prep.enabled() or (not cloud and not supported()):return
    resolver=stages.resolver_once(prep.resolve)
    with edit() as q:
        q.execute("""SELECT candidate.value FROM app_settings AS candidate
            WHERE candidate.key LIKE 'prodigi_prepare:%%'
            AND candidate.value->>'status' IN ('Needs review','Queued')
            AND candidate.value->'snapshot'->'identity'->>'ordinal'='1'
            AND NOT candidate.value ? 'unit_split'
            AND EXISTS (SELECT 1 FROM app_settings AS copy WHERE copy.key LIKE 'prodigi_prepare:%%'
                AND copy.value->'snapshot'->'identity'->>'order_id'=candidate.value->'snapshot'->'identity'->>'order_id'
                AND copy.value->'snapshot'->'identity'->>'line_id'=candidate.value->'snapshot'->'identity'->>'line_id'
                AND copy.value->'snapshot'->'identity'->>'ordinal'<>'1')
            ORDER BY candidate.updated_at LIMIT 2""")
        candidates=[r['value'] for r in q.fetchall()]
        for first in candidates:
            try:
                ids=allocation_ids(q,first)
                if not 2<=len(ids)<=MAX_ITEMS:continue
                job=dict(kind='unit-split',unit_ids=ids)
                units=values(q,job);source_group(units,resolver)
                oid,iid=prep.discover(first['snapshot'],prep.Client())
                sibling_query="SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s ORDER BY key"
                q.execute(sibling_query,(oid,));siblings_before=q.fetchall()
                siblings=[r['value'] for r in siblings_before]
                order=prep.Client().order(oid)
                from prodigi_upload_recovery import retire_expired_handoff
                retired=[v for v in siblings if retire_expired_handoff(q,v,prep.Client(),resolver,order=order)]
                if any(v.get('submission') or v.get('status') in ('Browser uploading','Selecting product','Checking dashboard QA')
                    or any((v.get(k) or {}).get('started') and not (v[k].get('verified'))
                    for k in ('browser','product_browser','dashboard_qa')) for v in siblings):continue
                item=next(i for i in order['items'] if str(i['id'])==iid)
                if str(order.get('id'))!=oid:raise ValueError('Supplier readback returned a different order during numbered separation.')
                guard(units,order,item,resolver)
                if cloud:
                    from prodigi_release_guard import scope, allocations
                    from prodigi_draft_worker import draft, configuration
                    if len(units)!=2 or configuration()!=cloud or not scope(first,cloud) or not item.get('sku'):continue
                    draft(order)
                    from prodigi_initial_artwork import current_permission
                    from prodigi_draft_worker import unique_import
                    if (order['recipient']['address']['countryCode'].upper()=='US'
                            or len(order['items'])!=1 or not all(current_permission(u,u['snapshot']) for u in units)
                            or any(u.get('api_artwork') or u.get('reset_generation') for u in units)):continue
                    with prep.connect() as conn,conn.cursor() as cur:
                        allocations(cur,units,cloud)
                    unique_import(prep.Client(),first['snapshot'],oid)
                    job['cloud_since']=cloud['numbered_guard_since']
                q.execute("""SELECT 1 FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
                    AND value->>'kind'='unit-split' AND value->>'order_id'=%s
                    AND value->>'phase'<>'Complete' LIMIT 1""",(oid,))
                if q.fetchone():continue # Finish this root's existing structural change first.
                q.execute('SELECT 1 FROM app_settings WHERE key=%s',('prodigi_submit_order:'+oid,))
                if q.fetchone():continue
                key='prodigi_merge:'+prep.digest(dict(order=oid,line=item['merchantReference'],ids=ids))[:32]
                q.execute('SELECT 1 FROM app_settings WHERE key=%s',(key,))
                if q.fetchone():continue
                # edit() rechecks every observed row and allocation membership
                # under all three write locks, after external reads finish.
                before=browser.business(order,'')
                job.update(policy=POLICY,phase=PHASE,order_id=oid,original_item_id=iid,
                    before=before,current=before,copies=[],edits=[],created_at=prep.now())
                save(q,key,job)
                for value in units:
                    value.update(unit_split=key,status=PHASE,message='Giving each edition its own supplier item before artwork and fresh whole-order QA.')
                    prep.save(q,value)
                for value in retired:prep.save(q,value)
                return key
            except (ValueError,KeyError,StopIteration):continue


def plan(q,key,job,provider,resolver):
    if job.get('add'):
        if job['add'].get('started'):
            reconcile_add(q,key,job,provider,resolver)
        elif datetime.now(timezone.utc)-datetime.fromisoformat(job['add']['claimed_at'])>timedelta(minutes=10):
            retry_unused(q,key,job,provider,resolver)
        return None
    # Only advance() can verify and commit the final quantity. Don't compete
    # with it for supplier reads and DB slots on every desktop poll.
    if job.get('edit') or len(job['copies'])==len(job['unit_ids'])-1:return None
    if job.get('retry_at') and datetime.fromisoformat(job['retry_at'])>datetime.now(timezone.utc):return None
    units,order=active_sources(q,job,provider,resolver)
    unit=units[len(job['copies'])+1];token=secrets.token_urlsafe(32)
    job['add']=dict(allocation_id=unit['allocation_id'],token_hash=prep.digest(token),started=False,
        before=browser.business(order,''),claimed_at=prep.now())
    save(q,key,job);mapping=unit['snapshot']['mapping']
    previous=(job.get('delivery_recovery_previous') or {}).get('add') or {}
    return dict(kind='merge-add',key='merge:'+key,token=token,environment='live',order_id=job['order_id'],
        fresh_split_retry=bool(job.get('unused_retries') or previous.get('allocation_id')==unit['allocation_id']),
        order_url='https://dashboard.prodigi.com/orders/'+job['order_id']+'/detail',reference=str(order['merchantReference']),
        sku=mapping['prodigi_code'],colour='' if mapping['frame']=='Unframed' else mapping['prodigi_frame_colour'],
        sha256=prep.digest(unit['snapshot']))


@stages.stale_result(None)
def claim():
    from prodigi_consolidation import supported
    if not supported() or not prep.enabled():return None
    with edit() as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase'=%s AND NOT value ? 'cloud_since'
            AND COALESCE((value->>'next_check_at')::timestamptz,'epoch')<=now()
            ORDER BY updated_at LIMIT 1""",(PHASE,))
        row=q.fetchone()
        if not row:return None
        try:return plan(q,row['key'],row['value'],prep.Client(),stages.resolver_once(prep.resolve))
        except ReadUnavailable:defer_read(q,row['key'],row['value']);return None
        except ValueError as error:stop(q,row['key'],row['value'],str(error))


def handoff(key,token,*,sha256=None,finish_event=False,stage='',error=''):
    from prodigi_consolidation import authorised
    holding=key.startswith('mergehold:')
    with edit() as q:
        raw,job=authorised(q,key,token)
        if job.get('kind')!='unit-split':return None
        if holding:raise ValueError('Numbered copies cannot use a duplicate-order hold.')
        args=(q,raw,job)
        provider,resolver=prep.Client(),stages.resolver_once(prep.resolve)
        return (permit(*args,sha256,provider,resolver) if not finish_event
            else finish(*args,provider,resolver,stage=stage,error=error))


def permit(q,key,job,sha256,provider,resolver):
    from prodigi_consolidation import supported
    add=job.get('add') or {}
    if not prep.enabled() or not supported() or job['phase']!=PHASE or add.get('started') is not False:
        raise ValueError('The numbered copy Add permit is unavailable.')
    if datetime.now(timezone.utc)-datetime.fromisoformat(add['claimed_at'])>timedelta(minutes=10):
        raise ValueError('The numbered copy Add permit expired.')
    units,order=active_sources(q,job,provider,resolver)
    unit=next(v for v in units if v['allocation_id']==add['allocation_id'])
    if sha256!=prep.digest(unit['snapshot']) or not same(add['before'],browser.business(order,'')):
        raise ValueError('The numbered source or supplier changed before Add.')
    add.update(started=True,permitted_at=prep.now());save(q,key,job)
    return dict(permitted=True,order_id=job['order_id'],operation='add-item')


def reconcile_add(q,key,job,provider,resolver):
    units=values(q,job);source_group(units,resolver)
    order=provider.order(job['order_id']);ready(order);add=job['add']
    old=add['before'];old_ids={str(i['id']) for i in old['items']}
    new=[i for i in order['items'] if str(i['id']) not in old_ids]
    stripped=browser.business(order,'');stripped['items']=[i for i in stripped['items'] if str(i['id']) in old_ids]
    if not add.get('started'):raise ValueError('Add stopped before permission. No numbered copy was added automatically.')
    if not new and same(stripped,old) and datetime.now(timezone.utc)-datetime.fromisoformat(add['permitted_at'])<timedelta(minutes=2):return
    if len(new)!=1 or not same(stripped,old):raise ValueError('Exactly one new blank supplier item could not be confirmed. Add will not be repeated.')
    item=new[0];unit=next(v for v in units if v['allocation_id']==add['allocation_id']);mapping=unit['snapshot']['mapping']
    from prodigi_qa import clean
    if (item.get('quantity')!=1 or item.get('sku')!=mapping['prodigi_code'] or browser.has_existing_artwork(item)
            or (mapping['frame']!='Unframed' and clean((item.get('attributes') or {}).get('color'))!=clean(mapping['prodigi_frame_colour']))):
        raise ValueError('The new blank item differs from its numbered product mapping.')
    job['copies'].append(dict(allocation_id=unit['allocation_id'],item_id=str(item['id'])))
    job.pop('unused_retries',None)  # Each subsequent blank copy has its own retry budget.
    job['current']=browser.business(order,'');job.pop('add');save(q,key,job)


def finish(q,key,job,provider,resolver,*,stage='',error=''):
    if job['phase']!=PHASE:return {'status':job['phase']}
    try:
        if (job.get('add') or {}).get('started') is False:
            # Browser text may contain customer data. Store only known classifications.
            step=stage if stage in ('open','readiness','product','product-search','product-select') else 'unknown'
            timeout=error in ('The expected Prodigi control did not finish loading.',
                              'Prodigi did not reach the expected upload state.')
            retry_unused(q,key,job,provider,resolver,step=step,timeout=timeout)
        else:reconcile_add(q,key,job,provider,resolver)
    except ReadUnavailable:defer_read(q,key,job)
    except ValueError as error:stop(q,key,job,str(error))
    return {'status':job['phase']}


def retry_unused(q,key,job,provider,resolver,*,step='expired',timeout=False):
    """Only an independently unchanged draft can retire an unused Add token."""
    _,order=active_sources(q,job,provider,resolver)
    add=job['add']
    if (add.get('started') is not False or 'permitted_at' in add or job.get('edit')
            or not same(add['before'],browser.business(order,''))):
        raise ValueError('The previous Add could not be proved unused on this draft.')
    add['failure']=dict(step=step,timeout=timeout)
    if job.get('unused_retries',0)>=3:
        from orders_delivery_recovery import SPLIT_ERROR
        raise ValueError(SPLIT_ERROR)
    job['unused_retries']=job.get('unused_retries',0)+1
    job['unused_history']=(job.get('unused_history',[])+[dict(claimed_at=add['claimed_at'],retired_at=prep.now(),**add['failure'])])[-3:]
    job.pop('add');job['retry_at']=(datetime.now(timezone.utc)+timedelta(seconds=60*job['unused_retries'])).isoformat()
    save(q,key,job)


def expected_edit(before,edit):
    result=deepcopy(before)
    matches=[i for i in result['items'] if str(i['id'])==edit['item_id']]
    if len(matches)!=1:raise ValueError('The exact quantity/reference edit item is missing.')
    matches[0].update(edit['body']);return result


def require_copy_references(job, order):
    """Bind the supplier's own references; v5 cannot PATCH item references."""
    for iid in [job['original_item_id'], *(copy['item_id'] for copy in job['copies'])]:
        items = [item for item in order['items'] if str(item['id']) == str(iid)]
        reference = items[0].get('merchantReference') if len(items) == 1 else None
        if (not isinstance(reference, str) or not reference.strip()
                or sum(item.get('merchantReference') == reference for item in order['items']) != 1):
            raise ValueError('Every numbered item requires its own existing supplier reference.')


@stages.stale_result(None)
def advance():
    """Commit one exact intent, PATCH once outside the lock, then read back only."""
    from prodigi_consolidation import supported,read_job
    if not prep.enabled() or not supported():return
    send=None
    with edit() as q:
        resolver=stages.resolver_once(prep.resolve)
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase'=%s AND NOT value ? 'cloud_since'
            AND COALESCE((value->>'next_check_at')::timestamptz,'epoch')<=now()
            ORDER BY updated_at LIMIT 1""",(PHASE,))
        row=q.fetchone()
        if not row:return
        key,job=row['key'],row['value']
        try:
            if job.get('add') or len(job['copies'])!=len(job['unit_ids'])-1:return
            pending=job.get('edit')
            if pending:return reconcile_edit(q,key,job,prep.Client(),resolver)
            units,order=active_sources(q,job,prep.Client(),resolver)
            require_copy_references(job, order)
            # OrderItemUpdateRequest has no merchantReference field. Keep any
            # historical verified reference receipts without sending them again.
            quantities=[edit for edit in job['edits'] if edit['body']=={'quantity':1}]
            if quantities:
                if len(quantities)!=1 or quantities[0]['item_id']!=job['original_item_id']:
                    raise ValueError('The numbered quantity edit history is ambiguous.')
                return adopt(q,key,job,units,order)
            send=dict(item_id=job['original_item_id'],body={'quantity':1})
            job['edit']=dict(**send,before=browser.business(order,''),intent_at=prep.now())
            save(q,key,job)
        except ReadUnavailable:
            send=None;defer_read(q,key,job)
        except ValueError as error:
            send=None;stop(q,key,job,str(error))
    if send:
        try:prep.Client().separate_numbered_item(job['order_id'],send['item_id'],send['body'])
        except ValueError:pass # Durable intent forbids a second PATCH, including after a timeout.
        with edit() as q:
            job=read_job(q,key)
            if job['phase']==PHASE and job.get('edit'):
                try:reconcile_edit(q,key,job,prep.Client(),stages.resolver_once(prep.resolve))
                except ReadUnavailable:defer_read(q,key,job)
                except ValueError as error:stop(q,key,job,str(error))


def reconcile_edit(q,key,job,provider,resolver):
    source_group(values(q,job),resolver)
    order=provider.order(job['order_id']);ready(order);edit=job['edit']
    current=browser.business(order,'')
    if same(expected_edit(edit['before'],edit),current):
        job['edits'].append(dict(item_id=edit['item_id'],body=edit['body'],verified_at=prep.now()))
        job['current']=current;job.pop('edit');save(q,key,job);return
    if same(edit['before'],current) and datetime.now(timezone.utc)-datetime.fromisoformat(edit['intent_at'])<timedelta(minutes=2):return
    raise ValueError('The quantity/reference edit is unconfirmed or the draft changed. The edit will not be repeated.')


def adopt(q,key,job,units,order):
    current=browser.business(order,'')
    if sum(i['quantity'] for i in current['items'])!=sum(i['quantity'] for i in job['before']['items']):
        raise ValueError('Total supplier quantity changed while separating numbered copies.')
    assignments=[dict(allocation_id=units[0]['allocation_id'],item_id=job['original_item_id']),*job['copies']]
    after=[]
    for value,copy in zip(units,assignments):
        if value['allocation_id']!=copy['allocation_id']:raise ValueError('Numbered ordinals changed before binding.')
        item=next(i for i in order['items'] if str(i['id'])==copy['item_id'])
        attached=job.get('cloud_since') and copy.get('api_receipt')
        if item['quantity']!=1 or (not attached and browser.has_existing_artwork(item)):
            raise ValueError('Unexpected artwork or quantity on a separated numbered copy.')
        binding=dict(policy=POLICY,key=key,allocation_id=value['allocation_id'],ordinal=value['snapshot']['identity']['ordinal'],
            order_id=job['order_id'],reference=order['merchantReference'],item_id=copy['item_id'],
            item_reference=item.get('merchantReference'),snapshot_hash=prep.digest(value['snapshot']))
        prep.validate_order(order,value['snapshot'],job['order_id'],copy['item_id'],binding=binding,allow_unselected=True)
        after.append(deepcopy(item))
        value.update(order_id=job['order_id'],item_id=copy['item_id'],consolidation_binding=binding,status='Queued',
            browser_requested=True,message='Numbered copies separated and total quantity verified. Queued for artwork and fresh whole-order QA.')
        if attached:
            from prodigi_draft_split import bind
            bind(value,copy,order,item)
        value.pop('last_failure',None);prep.save(q,value)
    job.update(phase='Complete',verified_at=prep.now(),after_items=after,current=current);save(q,key,job)


def bound_order(order,snapshot,binding,item_id):
    ready(order)
    identity=snapshot['identity']
    if (binding.get('policy')!=POLICY or not prep.binding_source_matches(snapshot,binding)
            or binding.get('allocation_id')!=snapshot['allocation_id'] or binding.get('ordinal')!=identity['ordinal']
            or str(order.get('id'))!=binding.get('order_id') or str(item_id)!=binding.get('item_id')
            or order.get('merchantReference')!=binding.get('reference')):
        raise ValueError('Numbered supplier item binding changed.')
    refs={str(identity['order_id']),str(identity['order_id']).rsplit('/',1)[-1],snapshot['order_reference'],snapshot['order_reference'].lstrip('#')}
    if str(order.get('merchantReference')) not in refs:raise ValueError('Numbered supplier root differs from its original Shopify order.')
    from prodigi_qa import address_matches
    if not address_matches(snapshot.get('recipient'),order.get('recipient')):raise ValueError('Numbered supplier address changed.')
    items=[i for i in order['items'] if str(i['id'])==str(item_id)]
    if len(items)!=1 or not binding.get('item_reference') or items[0].get('merchantReference')!=binding['item_reference']:
        raise ValueError('Numbered supplier item reference changed.')
    return order


def verified_baseline(q,value,before,order,resolver):
    """Adopt only the structure of a completed, independently read-back split.

    Empty after-items are the baseline. Subsequent sibling image/product changes
    still need their own original-byte/selection verification in upload recovery.
    """
    result=deepcopy(before);verified=[]
    if len(order.get('items',[]))<=len(result.get('items',[])) or not any(i.get('quantity',0)>1 for i in result.get('items',[])):
        return result,verified
    q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
        AND value->>'kind'='unit-split' AND value->>'phase'='Complete'
        AND value->>'order_id'=%s ORDER BY updated_at LIMIT 10""",(str(order['id']),))
    for row in q.fetchall():
        job=row['value'];iid=job['original_item_id']
        previous=[i for i in result['items'] if str(i['id'])==iid]
        old=[i for i in job['before']['items'] if str(i['id'])==iid]
        after=job.get('after_items') or []
        if len(previous)!=1 or previous[0].get('quantity')==1:continue
        if (job.get('policy')!=POLICY or value['allocation_id'] in job['unit_ids'] or len(old)!=1
                or len(after)!=len(job['unit_ids']) or old[0].get('quantity')!=len(after)
                or not same({'items':previous},{'items':old}) or any(i.get('quantity')!=1 or browser.has_existing_artwork(i) for i in after)):
            raise ValueError('The completed numbered split does not match the previous upload draft.')
        units=values(q,job)
        for unit in units:
            snap=resolver(unit['allocation_id'])
            if not prep.source_matches(unit,snap):raise ValueError('A separated numbered source changed.')
            binding=unit.get('consolidation_binding') or {}
            if binding.get('key')!=row['key'] or binding.get('policy')!=POLICY:
                raise ValueError('The separated numbered item has no verified binding.')
            prep.validate_order(order,snap,job['order_id'],unit['item_id'],binding=binding,allow_unselected=True)
        originals={str(i['id']) for i in result['items']}
        if len({str(i['id']) for i in after})!=len(after) or any(str(i['id']) in originals and str(i['id'])!=iid for i in after):
            raise ValueError('The separated numbered supplier items are ambiguous.')
        by_id={str(i['id']):i for i in after}
        if iid not in by_id:raise ValueError('The original numbered supplier item changed.')
        result['items']=[deepcopy(by_id[iid]) if str(i['id'])==iid else i for i in result['items']]
        result['items'].extend(deepcopy(i) for i in after if str(i['id'])!=iid)
        verified.append(row['key'])
    return result,verified
