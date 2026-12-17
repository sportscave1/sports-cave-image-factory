"""Same-draft quantity expansion. Each item POST has a committed single-use intent."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import logging
import re

import prodigi_api_artwork as api
import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_stage as stages
import prodigi_units as units
from prodigi_client import identifier, ReadUnavailable
from prodigi_draft_worker import configuration, draft, require


def line(original, snap, asset):
    require(re.fullmatch(api.UUID, asset), 'Original asset ID required.')
    mapping = snap['mapping']
    ref = str(snap['identity']['line_id']).split('/')[-1]
    require(ref.isdigit() and original['sku'] == mapping['prodigi_code']
            and not browser.has_existing_artwork(original), 'Unexpected original print line.')
    return dict(merchantReference=ref+'-sc-'+str(snap['identity']['ordinal']),
                quantity=1, sku=original['sku'], attributes=deepcopy(original.get('attributes') or {}),
                sizing='fitPrintArea', assets=[dict(printArea='default', assetId=asset)])


def reconcile(job, order, snap, provider):
    pending = job['cloud_intent']
    previous = job['current']
    current = browser.business(order,'')
    if units.same(previous,current):
        if datetime.now(timezone.utc) - datetime.fromisoformat(pending['at']) < timedelta(minutes=5):
            raise ReadUnavailable('Awaiting the same draft edit.')
        raise ValueError('Draft edit unconfirmed. Do not repeat the supplier mutation.')
    if pending['action'] == 'reduce':
        expected = units.expected_edit(previous, pending)
        require(units.same(expected,current), 'Unexpected quantity change.')
        job['edits'].append(dict(item_id=pending['item_id'],body=pending['body'],verified_at=prep.now()))
    else:
        require(pending['action']=='add', 'Unknown draft edit.')
        known = {str(x['id']) for x in previous['items']}
        new = [x for x in order['items'] if str(x['id']) not in known]
        stripped = deepcopy(current)
        stripped['items'] = [x for x in stripped['items'] if str(x['id']) in known]
        require(len(new)==1 and units.same(previous,stripped), 'Unexpected sibling change during Add.')
        item = new[0]
        body = pending['body']
        require(all(item.get(k)==body[k] for k in ('merchantReference','sku','quantity','sizing'))
                and (item.get('attributes') or {})==body['attributes']
                and sum(x.get('merchantReference')==body['merchantReference'] for x in order['items'])==1
                and snap['allocation_id']==pending['allocation_id']
                and snap['output']['sha256']==pending['sha256'], 'Added line identity changed.')
        receipt = dict(policy=api.POLICY, asset_id=body['assets'][0]['assetId'],
                       order_id=job['order_id'],item_id=identifier(item['id']),
                       source_sha256=pending['sha256'],target_assets=[],phase='patch_intent',
                       name=pending['name'],attempts=1,patch_at=pending['at'])
        require(api.verify_saved(provider,item,receipt,snap) is True, 'Added original mismatch.')
        job['copies'].append(dict(allocation_id=snap['allocation_id'],item_id=receipt['item_id'],
                                  api_receipt=receipt,reference=body['merchantReference']))
    job['current']=current
    del job['cloud_intent']


def bind(value, copy, order, item):
    receipt = deepcopy(copy['api_receipt'])
    snap = value['snapshot']
    require(item['merchantReference']==copy['reference'] and receipt['source_sha256']==snap['output']['sha256']
            and receipt['item_id']==str(item['id']) and receipt['order_id']==str(order['id'])
            and api.verify_saved(prep.Client(),item,receipt,snap) is True, 'Copy readback changed.')
    receipt['before']=deepcopy(order)
    value['api_artwork']=receipt
    api.finish(value,order,item,snap,lambda _:None)


def send(client, oid, intent, auth):
    require(client.mode=='live' and auth and configuration()==auth, 'Stale cloud approval.')
    url = 'https://api.prodigi.com/v5/orders/'+identifier(oid)+'/items'
    if intent['action']=='reduce':
        require(intent['body']=={'quantity':1}, 'Only reduce to one copy.')
        url += '/'+identifier(intent['item_id'])
        method = 'PATCH'
    else:
        require(intent['action']=='add' and intent['body']['quantity']==1
                and intent['body']['assets']==[dict(printArea='default',assetId=intent['asset_id'])],
                'Only the pinned extra numbered print is permitted.')
        method = 'POST'
    # No automatic transport retries. Even on timeout the next pass is GET only.
    response=client.transport.request(method,url,headers={'X-API-Key':client.key},json=intent['body'],
                                      timeout=(5,35),allow_redirects=False)
    if response.status_code not in (200,201):
        raise ReadUnavailable('Read back the same order. Do not repeat the edit.')


def prepare(q,key,job,auth,client):
    from prodigi_initial_artwork import current_permission
    from prodigi_release_guard import scope, allocations
    resolver = stages.resolver_once(prep.resolve)
    group=units.values(q,job)
    units.source_group(group,resolver)
    require(job.get('policy')==units.POLICY and job.get('cloud_since')==auth['numbered_guard_since']
            and not job.get('add') and not job.get('edit') and scope(group[0],auth) and all(current_permission(v,v['snapshot']) for v in group)
            and len({v['snapshot']['output']['sha256'] for v in group})==len(group),
            'Allocation scope or source changed.')
    require(units.allocation_ids(q,group[0])==job['unit_ids'], 'Allocation membership changed.')
    with prep.connect() as conn,conn.cursor() as cur:
        allocations(cur,group,auth)
    q.execute('SELECT 1 FROM app_settings WHERE key=%s',('prodigi_submit_order:'+job['order_id'],))
    require(not q.fetchone(), 'Submission already reserved.')
    order=client.order(job['order_id'])
    draft(order)
    require(str(order['id'])==job['order_id'], 'Wrong supplier draft.')
    index=len(job['copies'])+1
    snap=group[index]['snapshot'] if index<len(group) else None
    if job.get('cloud_intent'):
        reconcile(job,order,snap,client)
        units.save(q,key,job)
        return
    require(units.same(job['current'],browser.business(order,'')), 'Draft changed outside the split.')
    units.require_copy_references(job,order)
    if job['edits']:
        return units.adopt(q,key,job,group,order)
    original,=[x for x in order['items'] if str(x['id'])==job['original_item_id']]
    require(original['quantity']==len(group) and not browser.has_existing_artwork(original),
            'The original quantity or blank asset changed.')
    if snap is None:
        intent=dict(action='reduce',item_id=job['original_item_id'],body={'quantity':1})
    else:
        from prodigi_dashboard_qa import identity_proof
        require(identity_proof(snap), 'Source proof missing.')
        adapter=api.Adapter(client)
        name='SC-SPLIT-'+str(snap['allocation_id'])+'-'+snap['output']['sha256'][:24]
        staged=job.get('staged_asset')
        if not staged:
            # Never ingest inside the read/compare stage. Commit one intent first.
            if not job.get('ingesting'):
                job['ingesting']=dict(name=name,at=prep.now())
                units.save(q,key,job)
                return dict(action='ingest',name=name,snapshot=snap)
            require(job['ingesting']['name']==name,'Changed ingestion source.')
            rows=[x for x in adapter.assets() if x.get('name') in (name,name+'.jpg')]
            if not rows:
                raise ReadUnavailable('Waiting for the retained original.')
            require(len(rows)==1, 'Duplicate retained assets.')
            job['staged_asset']=dict(id=rows[0]['id'],name=name)
            del job['ingesting']
            units.save(q,key,job)
            return
        require(staged['name']==name, 'Staged asset changed.')
        api.verify_asset(adapter,staged['id'],snap)
        body=line(original,snap,staged['id'])
        require(not any(x.get('merchantReference')==body['merchantReference'] for x in order['items']),
                'Copy reference already in use.')
        intent=dict(action='add',body=body,allocation_id=snap['allocation_id'],name=name,
                    sha256=snap['output']['sha256'],asset_id=staged['id'])
        del job['staged_asset']
    intent['at']=prep.now()
    job['cloud_intent']=intent
    units.save(q,key,job)
    return intent


def advance(auth):
    client=prep.Client()
    with units.edit() as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase'=%s AND value->>'cloud_since'=%s
            AND COALESCE((value->>'next_check_at')::timestamptz,'epoch')<=now()
            ORDER BY updated_at LIMIT 1""",(units.PHASE,auth['numbered_guard_since']))
        row=q.fetchone()
        if not row:
            return
        key,job=row['key'],row['value']
        original=deepcopy(job)
        try:
            intent=prepare(q,key,job,auth,client)
        except stages.Changed:
            raise
        except Exception as exc:
            # Discard any partial adoption. Keep committed intents intact.
            logging.warning('Draft split deferred kind=%s',type(exc).__name__)
            q.pending.clear()
            # Before any structural intent, hand back an unresolved draft to
            # the original blank-item workflow. After an intent never re-add.
            if original.get('read_failures',0)>=4:
                if not original.get('cloud_intent') and not original['copies'] and not original['edits']:
                    original.pop('cloud_since')
                    original.pop('ingesting',None)
                    original.pop('staged_asset',None)
                    units.save(q,key,original)
                else:
                    units.stop(q,key,original,'Verify the existing draft and item count. No uncertain edit will be repeated.')
            else:
                units.defer_read(q,key,original)
            return
    if intent and intent['action']=='ingest':
        from prodigi_artwork import issue
        from prodigi_consolidation import read_job
        require(configuration()==auth, 'Automation configuration changed.')
        asset=api.Adapter(client).ingest(issue(intent['snapshot']),intent['name'])
        with units.edit() as q:
            latest=read_job(q,key)
            if latest.get('ingesting')==job['ingesting'] and latest['phase']==units.PHASE:
                latest['staged_asset']=dict(id=asset['id'],name=intent['name'])
                del latest['ingesting']
                units.save(q,key,latest)
    elif intent:
        send(client,job['order_id'],intent,auth)
