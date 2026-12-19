"""Owner-selected technical-only TEST readiness; never a visual/supplier approval.

Rollout is explicit. Reads never enqueue; the existing preparation worker drains
durable checkpoints. Network/file validation runs outside the commit transaction.
"""
import json
import logging
import os
import threading
import uuid
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import auto_editions as ae

METHOD='auto-editions-technical-v1'
ACTOR='automatic:'+METHOD
LEASE_SECONDS=90
MAX_RUN_SECONDS=900
UNAVAILABLE = 'Cloud verification unavailable. Check Worker Diagnostics, then retry verification.'
LOCK_FAILURE = 'Database contention interrupted the technical verification commit.'
RETRYABLE_SQL = ('40001','40P01','55P03')


class VerificationOwnershipLost(RuntimeError):
    pass
_colour_snapshot=ContextVar('technical-colour-read-snapshot',default=None)


def enabled():
    return os.getenv('AUTO_EDITIONS_TECHNICAL_FLOW_ENABLED','').lower()=='true'


@contextmanager
def colour_snapshot(connect):
    """One policy read per status/layout batch, never one database read per row."""
    config=None
    if enabled():
        from auto_editions_colour_store import configuration
        config=configuration(connect)
    token=_colour_snapshot.set(config)
    try:yield
    finally:_colour_snapshot.reset(token)


def resolve_colour(source):
    from auto_editions_colour_policy import resolve
    config=_colour_snapshot.get()
    try:return resolve(source,policies=config['policies'],memberships=config['memberships'],default_group=config['default_group']) if config else resolve(source)
    except OSError as error:raise ValueError('Approved colour policy registry is unavailable. Restore the existing verified registry before retrying.') from error


def certificate(record):
    from auto_editions_bulk import evidence
    m=evidence(record)
    from auto_editions_artwork_recovery import require_export_evidence
    require_export_evidence(m)
    policy=_verified_source_roles(m)
    return dict(method=METHOD,actor_id=ACTOR,preparation_hash=record['hash'],
                source=record['manifest']['source'],test_only=True,
                evidence_hash=ae.fingerprint(dict(proofs=record['proofs'],receipts=record['receipts'])),
                technical_verified=True,colour=record['manifest'].get('colour_evidence'),colour_policy=policy)


def repair_evidence(record):
    """Admission for a fresh native export, never a completion certificate.

    Broken historical receipts are preserved and cannot certify any upload.
    The replacement pipeline must create and verify an entirely new package.
    """
    from auto_editions_bulk import evidence
    m=evidence(record,require_receipts=False)
    return dict(repair_only=True,source=m['source'],colour_policy=_verified_source_roles(m))


def _verified_source_roles(m):
    inspection=m.get('source_inspection') or {};doc=inspection.get('document') or {}
    if doc.get('mode') not in ('RGB','DocumentMode.RGB'):
        raise ValueError('Source colour mode is not verified RGB. CMYK conversion requires the existing explicit colour policy; no profile was reassigned.')
    policy=None
    if not doc.get('profile'):
        _,policy=resolve_colour(m['source'])
        if doc.get('mode') not in ('RGB','DocumentMode.RGB') or doc.get('bits_per_channel') not in (8,'BitsPerChannelType.EIGHT'):
            raise ValueError('Approved untagged policy requires verified legacy RGB8 source evidence. CMYK conversion is not authorised.')
    from auto_editions_onboarding import detect
    roles=detect(inspection,m['edition_total'],colour_policy=policy,source=m['source'])
    if roles['number_layer']!=m.get('number_layer_name') or roles['plaque_layer']!=m.get('plaque_layer_name'):
        raise ValueError('Stored editable-number/plaque roles differ from the verified inspection.')
    return policy


def current(value,manifest):
    """No visual_approved flag, AI evidence, production certificate or allocation."""
    return current_identity(value,ae.fingerprint(manifest),manifest['source'],manifest.get('colour_evidence'))


def current_identity(value,digest,source,colour_evidence):
    """Lightweight read projection; full manifests stay out of status polling."""
    if not enabled():return False
    if (value.get('method')!=METHOD or value.get('actor_id')!=ACTOR
            or value.get('preparation_hash')!=digest
            or value.get('source')!=source or value.get('test_only') is not True
            or value.get('technical_verified') is not True
            or value.get('colour')!=colour_evidence):return False
    import re
    if not re.fullmatch('[a-f0-9]{64}',str(value.get('evidence_hash',''))):return False
    colour=colour_evidence or {}
    policy=value.get('colour_policy') or colour.get('policy')
    if policy:
        try:
            if resolve_colour(source)[1]!=policy:return False
        except ValueError:return False
    return True


# Reviewed file changes only. A title or product match alone never authorises a move.
REVIEWED_REMAPS = {
    'dabf80ee369b7fc979250ec39a90e1c8bd8c5327e733e954e7d4d42ff7c34f3b': (
        'd9a1b0edafe15502f437bb5da0cdfe39047ad9c5c0a43630ff472e0ca8899895',
        {"file_id":"id:u1tYiAa2O-AAAAAAAADHxg","revision":"0166185dc89742a000000036d367e13","product_gid":"gid://shopify/Product/10176601555251","content_hash":"a1da0558457d6ad24a848cee7adbd2c12dcf9e246e89b543bd58fbea3b6f5550"},
        {"file_id":"id:u1tYiAa2O-AAAAAAAAAnDA","revision":"0165da2486fc2fb000000036d367e13","product_gid":"gid://shopify/Product/10176601555251","content_hash":"b58e25381ded08e91708ae77b4d412231c571ea3006c1190734664f029202a3f"}),
}


def reviewed_remap(row, detail):
    pair = REVIEWED_REMAPS.get(row.get('preparation_hash'))
    return bool(pair and not row.get('replacement') and row.get('source') == pair[1]
        and detail.get('source') == pair[1] and detail.get('user_requested') is True
        and detail.get('product_gid') == pair[1]['product_gid']
        and detail.get('file_id') == pair[1]['file_id'] and detail.get('allocation_id')
        and detail.get('state') in ('Queued', 'Waiting', 'Diagnosing'))


def remap_request(cur, q, layouts, manifest, digest):
    if (digest not in REVIEWED_REMAPS or len(layouts) != 1 or layouts[0]['variant_id'] != '*'
            or layouts[0]['preparation_hash'] != REVIEWED_REMAPS[digest][0]
            or manifest.get('reset_request_id') or ae.fingerprint(manifest) != digest
            or q['preparation_hash'] != digest or q['source'] != manifest['source']):
        return None
    from auto_editions_repair import latest
    request = latest(cur, q['product_gid'])
    if not request or not request['actor_id'] or not reviewed_remap(q, request['detail']):
        return None
    cur.execute("""SELECT 1 FROM edition_orders e WHERE id=%s AND shopify_product_gid=%s
        AND status='assigned' AND allocation_valid AND identity_enforced AND invalidated_at IS NULL
        AND to_jsonb(e)->>'cancelled_at' IS NULL
        AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false') FOR SHARE""",
        (request['detail']['allocation_id'], q['product_gid']))
    return request if cur.fetchone() else None


def refresh_handoff(cur,q,layouts,manifest,digest):
    """Bind an approved product refresh to its exact prior automatic TEST layout."""
    source=manifest['source']
    if (q.get('replacement') or manifest.get('reset_request_id') or len(layouts)!=1
            or layouts[0]['variant_id']!='*' or layouts[0]['approval'].get('method')!=METHOD
            or q.get('preparation_hash')!=digest or ae.fingerprint(manifest)!=digest
            or q['source']!=source or q['file_id']!=source['file_id'] or q['product_gid']!=source['product_gid']):
        return None
    cur.execute("""SELECT a.actor_id AS actor,a.detail->>'operation' AS id,p.manifest->'source' AS source
        FROM auto_edition_onboarding_audit a
        JOIN product_psd_mapping_audit m ON m.shopify_product_gid=a.product_gid
          AND m.action='replace' AND m.actor_id=a.actor_id
          AND m.after_state->>'upload_operation'=a.detail->>'operation'
        JOIN product_psd_mappings live ON live.shopify_product_gid=a.product_gid
          AND live.updated_at=(m.after_state->>'updated_at')::timestamptz
          AND live.dropbox_file_id=m.after_state->>'dropbox_file_id'
        JOIN auto_edition_preparations p ON p.hash=%s
          AND p.manifest->'source'->>'product_gid'=a.product_gid
          AND p.manifest->'source'->>'file_id'=m.before_state->>'dropbox_file_id'
        WHERE a.product_gid=%s AND a.event='refresh_upload_queued' AND a.actor_id<>''
          AND a.detail->>'operation'<>'' AND a.detail->'source'=%s::jsonb
          AND live.dropbox_file_id=a.detail->'source'->>'file_id'
          AND m.after_state->'source'->>'id'=live.dropbox_file_id
          AND m.after_state->'source'->>'rev'=a.detail->'source'->>'revision'
          AND m.after_state->'source'->>'content_hash'=a.detail->'source'->>'content_hash'
          AND (SELECT r.detail->>'hash' FROM auto_edition_onboarding_audit r
               WHERE r.product_gid=a.product_gid AND r.event='technical_cloud_ready' AND r.id<a.id
               ORDER BY r.id DESC LIMIT 1)=p.hash LIMIT 2""",
        (layouts[0]['preparation_hash'],q['product_gid'],json.dumps(source)))
    matches=cur.fetchall()
    if matches:
        return matches[0] if len(matches)==1 else None
    # Manual replacement writes both audit rows in the same transaction.
    # Older rows without a pinned revision need an explicit, current repair
    # request for these exact bytes. Never infer approval from a title/path.
    cur.execute("""SELECT m.actor_id AS actor,'manual-'||m.id AS id,p.manifest->'source' AS source
        FROM product_psd_mapping_audit m
        JOIN product_psd_mappings live ON live.shopify_product_gid=m.shopify_product_gid
          AND live.updated_at=m.created_at AND live.actor_id=m.actor_id AND live.source='manual'
          AND live.dropbox_file_id=m.after_state->>'dropbox_file_id'
          AND live.file_path=m.after_state->>'file_path'
        JOIN auto_edition_onboarding_audit a ON a.product_gid=m.shopify_product_gid
          AND a.actor_id=m.actor_id AND a.created_at=m.created_at AND a.event='mapping_confirmed'
        JOIN auto_edition_preparations p ON p.hash=%s
          AND p.manifest->'source'->>'product_gid'=a.product_gid
          AND p.manifest->'source'->>'file_id'=m.before_state->>'dropbox_file_id'
        WHERE a.product_gid=%s AND live.dropbox_file_id=%s AND m.action='replace' AND m.actor_id<>''
          AND m.after_state->>'verified'='true' AND m.after_state->>'state'='Linked'
          AND m.after_state->>'source'='manual' AND m.after_state->>'shopify_product_gid'=a.product_gid
          AND m.before_state->>'dropbox_file_id'<>live.dropbox_file_id
          AND NOT (m.after_state ?| ARRAY['upload_operation','manual_takeover_operation'])
          AND (SELECT r.detail->>'hash' FROM auto_edition_onboarding_audit r
               WHERE r.product_gid=a.product_gid AND r.event='technical_cloud_ready' AND r.id<a.id
               ORDER BY r.id DESC LIMIT 1)=p.hash
          AND (a.detail->'source'=%s::jsonb OR (a.detail='{}'::jsonb AND
               (SELECT r.actor_id<>'' AND r.detail->>'user_requested'='true'
                 AND r.detail->>'file_id'=live.dropbox_file_id AND r.detail->'source'=%s::jsonb
                 AND r.detail->>'state' IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing')
                FROM auto_edition_onboarding_audit r WHERE r.product_gid=a.product_gid
                 AND r.id>a.id AND r.event='edition_repair_request' ORDER BY r.id DESC LIMIT 1)))
        LIMIT 2""",(layouts[0]['preparation_hash'],q['product_gid'],q['file_id'],json.dumps(source),json.dumps(source)))
    matches=cur.fetchall()
    return matches[0] if len(matches)==1 else None


@contextmanager
def retirement_colour(refresh,approval,value):
    """Recheck a retired TEST source under its recorded workflow, never the new PSD."""
    config=_colour_snapshot.get()
    colour=approval.get('colour') or {}
    policy=colour.get('policy') or {}
    scope=policy.get('scope') or {}
    source=approval.get('source')
    # Only an audited refresh with an identical ICC and the exact historical
    # membership may use this selector. resolve_colour still checks the receipt
    # digest, provenance, approved policy, source identity and conflicts.
    if (not refresh or not config or approval.get('method')!=METHOD
            or scope.get('kind')!='verified_workflow' or not policy.get('group')
            or not colour.get('icc_sha256') or colour['icc_sha256']!=policy.get('icc_sha256')
            or colour['icc_sha256']!=(value.get('colour') or {}).get('icc_sha256')
            or source!=refresh['source'] or not any(
                r.get('source')==source and r.get('workflow_id')==scope.get('workflow_id')
                and r.get('policy_approval_hash')==policy.get('approval_hash')
                for r in config['memberships'])):
        yield
        return
    token=_colour_snapshot.set({**config,'default_group':policy['group']})
    try:
        yield
    finally:
        _colour_snapshot.reset(token)


def supersede_replaced_test_layout(cur,q,record,layouts,value):
    """Only a completed, audited replacement may move an unrestricted TEST layout.

    Called inside the fenced technical commit, after fresh cloud/source checks.
    Historical human TEST approvals are archived, never carried forward. The
    replacement receives only its freshly verified technical certificate.
    """
    pending=q.get('replacement') or {};previous=pending.get('previous') or {}
    m=record['manifest'];digest=record['hash']
    updated=(pending.get('updated_source')==m['source']
        and (previous.get('source') or {}).get('file_id')==m['source']['file_id']
        and (previous.get('source') or {}).get('product_gid')==m['source']['product_gid'])
    allowed=(len(layouts)==1 and layouts[0]['variant_id']=='*'
        and pending.get('stage')=='Complete' and pending.get('actor')
        and pending.get('id')==m.get('reset_request_id')
        and pending.get('preparation_hash')==digest and pending.get('source')==m['source']
        and previous.get('status')=='Cloud Ready' and (previous.get('source')==m['source'] or updated)
        and previous.get('file_id')==q['file_id']
        and previous.get('edition_total') in (None,m['edition_total'])
        and previous.get('preparation_hash')==layouts[0]['preparation_hash'])
    remap=remap_request(cur,q,layouts,m,digest) if not allowed else None
    refresh=None if allowed or remap or digest in REVIEWED_REMAPS else refresh_handoff(cur,q,layouts,m,digest)
    if remap:
        previous={'source':REVIEWED_REMAPS[digest][2]}
        pending={'actor':remap['actor_id'],'id':remap['detail']['request_id']}
    elif refresh:
        pending=refresh
        previous={'source':refresh['source']}
    elif not allowed:raise ValueError('Conflicting retained layout. Use explicit reset/repair; no layout was replaced.')
    old=layouts[0];approval=old['approval']
    cur.execute('SELECT * FROM auto_edition_preparations WHERE hash=%s',(old['preparation_hash'],))
    retained=cur.fetchone()
    # Early Cloud Ready imports did not persist q.edition_total and used this
    # exact, unrestricted human TEST schema. A completed same-file revision
    # replacement may retire it; no human/production authority is inherited.
    legacy=(updated and previous.get('source')!=m['source']
        and set(approval)=={'actor_id','preparation_hash','test_only','pixel_exact','visual_approved'}
        and approval.get('test_only') is True and approval.get('pixel_exact') is True
        and approval.get('visual_approved') is True and bool(approval.get('actor_id')))
    with retirement_colour(refresh,approval,value):
        automatic=(set(approval)==set(value) and retained is not None
            and current(approval,retained['manifest'])
            and approval.get('evidence_hash')==ae.fingerprint(dict(proofs=retained['proofs'],receipts=retained['receipts'])))
        if (not retained or retained['manifest']['source']!=previous.get('source')
                or ae.fingerprint(retained['manifest'])!=old['preparation_hash']
                or retained['manifest']['edition_total']!=m['edition_total']
                or not (automatic or legacy)
                or ae.status(retained['manifest'],approval)!='TEST READY'):
            raise ValueError('Retained layout is restricted or its technical evidence changed; explicit review is required.')
    if not remap and not refresh:
        cur.execute("""SELECT 1 FROM auto_edition_onboarding_audit WHERE product_gid=%s AND actor_id=%s
            AND event='reset_requested' AND detail->>'request_id'=%s AND detail->'previous'=%s::jsonb LIMIT 1""",
            (q['product_gid'],pending['actor'],pending['id'],json.dumps(previous)))
        if not cur.fetchone():raise ValueError('Retained layout replacement has no matching owner request.')
    from auto_editions_onboarding_store import Queue
    Queue.audit(cur,q['product_gid'],ACTOR,'technical_layout_superseded',dict(request_id=pending['id'],
        requested_by=pending['actor'],previous=json.loads(json.dumps(dict(old),default=str)),
        preparation_hash=digest,test_only=True))
    cur.execute("""UPDATE auto_edition_layouts SET preparation_hash=%s,approval=%s::jsonb,updated_at=now()
        WHERE product_gid=%s AND variant_id='*' AND preparation_hash=%s""",
        (digest,json.dumps(value),q['product_gid'],old['preparation_hash']))
    return [{**old,'preparation_hash':digest,'approval':value}]


def project(row,valid,uploaded,*,writable=False,now=None):
    from datetime import datetime,timezone
    from auto_editions_status import reason
    now=now or datetime.now(timezone.utc)
    status=row.get('status');digest=row.get('preparation_hash');mapped=row.get('dropbox_file_id')
    job=row.get('technical_state');reset=row.get('replacement') or {};cancel=row.get('reset_cancellation') or {}
    state='Failed';why=reason(row.get('reason')) or 'Technical processing cannot proceed. Inspect Worker Diagnostics.';actions=[]
    stage=('Technical validation' if digest and status in ('Blocked','Awaiting preparation') else row.get('reason') or status or 'Not mapped')
    if not mapped:state='Not Mapped';why='Add a valid PSD mapping to start automatic processing.'
    elif row.get('file_id')!=mapped:why='Mapping and preparation identity differ. Reconnect the exact source.';actions=['connect']
    elif status=='Cloud Ready':
        cert=row.get('technical_approval')
        if valid and uploaded and row.get('hash_count')==1 and (row.get('approved') is True or (cert and current_identity(cert,digest,row.get('prepared_source'),row.get('technical_colour')))):state='Cloud Ready';why='Required technical checks and durable uploads verified. TEST downloads only.'
        else:why='Current source, technical evidence or immutable upload receipts are inconsistent.'
    elif status=='Awaiting preparation' and not digest:
        if row.get('priority',0)>0:state='Uploading';why='Durably queued for Companion preparation.'
        else:why='Deliberately deferred/excluded. Automatic processing is paused for this design.'
    elif status=='Preparing':
        until=row.get('lease_until')
        if isinstance(until,str):until=datetime.fromisoformat(until.replace('Z','+00:00'))
        if until and until>now:state='Uploading';why='Companion '+str(stage).lower()+'.'
        else:why='Companion lease expired. Owned recovery must complete before this design can continue.'
    elif digest and status in ('Blocked','Awaiting preparation'):
        if job=='Failed':why=reason(row.get('technical_reason')) or 'Technical verification failed.';actions=['retry']
        elif job=='Superseded':why=reason(row.get('technical_reason')) or 'Preparation changed during verification.'
        elif row.get('priority',0)<=0:why='Deliberately deferred/excluded; retained preparation is protected.'
        elif not valid:why='Current source, edition geometry or pixel proofs are incomplete or stale.'
        elif job in (None,'Pending','Processing'):
            until=row.get('technical_lease_until')
            if isinstance(until,str):until=datetime.fromisoformat(until.replace('Z','+00:00'))
            if job=='Processing' and (not until or until<=now):why='Technical verification lease expired. Recovery is pending.'
            else:
                state='Uploading';why=(reason(row.get('technical_reason')) or 'Verifying retained preparation and cloud receipts.') if job=='Processing' else 'Queued technical verification'
                stage='Verifying' if job=='Processing' else 'Queued technical verification'
        else:why='Technical completion checkpoint differs from the current preparation.'
    elif status in ('Blocked','Needs PSD Repair'):actions=['retry']
    if state=='Failed':
        from worker_diagnostics import explain
        if explain(why)['code'] in ('PROFILE_MISSING','COLOUR_POLICY_PENDING','PROFILE_INSPECTOR_FAILURE','COLOUR_INCOMPATIBLE','ICC_MISMATCH'):actions+=['colour-review']
    if reset.get('stage') in ('Discovering','Queued','Preparing'):
        state='Uploading';stage=reset['stage'];why='Existing explicit reset/reprocess is running.';actions=[]
    elif reset.get('stage')=='Failed':
        state='Failed';stage=reset.get('failure_status') or 'Failed'
        why=reason(reset.get('reason')) or 'Native replacement failed; the retained preparation is protected.'
        actions=['retry']
    if cancel.get('stage') in ('Cancelling','Confirmed'):
        state='Uploading';stage='Cancelling';why='Waiting for owned Companion safe-stop acknowledgement.';actions=[]
    return dict(product_gid=row['product_gid'],status=state,icon='✓' if state=='Cloud Ready' else '',reason=why,
        substage=stage,uploaded=uploaded,preparation_hash=digest,approval_status=None,
        mapping_file_id=mapped,actions=(actions+(['preview'] if digest else [])) if writable else [],
        checkpoint=stage,checkpoint_at=str(row.get('technical_updated_at') or row.get('updated_at') or '') or None,
        reset_allowed=bool(writable and state!='Uploading'),cancelling=cancel.get('stage') in ('Cancelling','Confirmed'))


ELIGIBLE="""q.status IN ('Blocked','Awaiting preparation') AND q.preparation_hash IS NOT NULL AND q.priority>0
 AND m.dropbox_file_id=q.file_id AND q.source=p.manifest->'source'
 AND COALESCE(to_jsonb(q)->'replacement'->>'stage','') NOT IN ('Discovering','Queued','Preparing','Failed')
 AND COALESCE(to_jsonb(q)->'replacement'->>'manual_required','false')<>'true'
 AND COALESCE(to_jsonb(q)->'reset_cancellation'->>'stage','') NOT IN ('Cancelling','Confirmed')
 AND NOT EXISTS(SELECT 1 FROM auto_edition_review_jobs j WHERE j.product_gid=q.product_gid AND j.state IN ('Pending','Processing'))"""


def backlog(connect):
    """Read-only dry run. No provider access, claims, policy writes or enqueue."""
    with connect() as conn,conn.cursor() as cur:
        cur.execute("""SELECT q.product_gid,q.status,q.reason,q.priority,q.preparation_hash,
            to_jsonb(q)->'replacement' AS replacement,to_jsonb(q)->'reset_cancellation' AS reset_cancellation,
            m.dropbox_file_id,p.hash,p.manifest,p.proofs,p.receipts
            FROM auto_edition_onboarding q LEFT JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid
            LEFT JOIN auto_edition_preparations p ON p.hash=q.preparation_hash ORDER BY q.product_gid""")
        rows=cur.fetchall()
    result=[]
    for row in rows:
        why='';group='Technical failure'
        if row['status']=='Cloud Ready':group='Protected Cloud Ready'
        elif row['status']=='Preparing' or (row.get('replacement') or {}).get('stage') in ('Discovering','Queued','Preparing'):group='Protected active'
        elif row['priority']==0:group='Protected deferred/excluded'
        elif (row.get('replacement') or {}).get('manual_required') or (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed'):group='Protected reset'
        elif row['status']=='Awaiting preparation':group='Existing queue'
        elif row['status']=='Blocked' and row.get('hash'):
            try:
                if row['manifest']['source']['file_id']!=row['dropbox_file_id']:raise ValueError('Mapping differs from retained source.')
                certificate(row);group='Candidate for current-source / cloud verification'
            except (ValueError,KeyError,TypeError) as error:
                why=str(error)
                if why=='Complete immutable upload receipts required.':group='Requires immutable receipt recovery'
        result.append(dict(product_gid=row['product_gid'],status=row['status'],group=group,reason=why or row['reason'],hash=row['preparation_hash']))
    return result


class Technical:
    def __init__(self,connect):self.connect=connect

    @staticmethod
    def reserve_import(cur,pid,digest):
        """Reserve the exact checkpoint in its import transaction, before seed
        can expose it to a worker without the freshly validated local files.
        No new schema: an interrupted importer uses normal lease recovery.
        """
        if not enabled():return None
        token=str(uuid.uuid4())
        from worker_health import control
        if control(cur)['paused']:return None
        cur.execute("""INSERT INTO auto_edition_technical_checks
            (product_gid,preparation_hash,checkpoint_at,state,attempts,lease_token,lease_until,reason)
            SELECT q.product_gid,q.preparation_hash,q.updated_at,'Processing',1,%s,
                now()+%s*interval '1 second','Verifying imported assets'
            FROM auto_edition_onboarding q
            JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid
            JOIN auto_edition_preparations p ON p.hash=q.preparation_hash
            WHERE q.product_gid=%s AND q.preparation_hash=%s AND """+ELIGIBLE+"""
            ON CONFLICT DO NOTHING RETURNING *""",(token,LEASE_SECONDS,pid,digest))
        row=cur.fetchone()
        if row:
            from auto_editions_onboarding_store import Queue
            Queue.audit(cur,pid,ACTOR,'technical_claimed',dict(hash=digest,attempt=1,lease=token,local_import=True))
        return dict(row) if row else None

    def repair_exports(self,pid,actor,request_id):
        """Explicit failed-only repair; reuse the preserved replacement pipeline.

        Nothing is unlinked. The normal discovery, source, Photoshop, upload and
        final-generation fences still run before the retained package is replaced.
        """
        from auto_editions_store import Preparations
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("""SELECT q.*,t.state AS technical_state,t.reason AS technical_reason
                FROM auto_edition_onboarding q JOIN auto_edition_technical_checks t
                ON t.product_gid=q.product_gid AND t.preparation_hash=q.preparation_hash AND t.checkpoint_at=q.updated_at
                WHERE q.product_gid=%s""",(pid,));row=cur.fetchone()
        if not row or row['status']!='Blocked' or row['technical_state']!='Failed' or row['priority']<=0:
            raise ValueError('Only an unsuccessful retained technical preparation can be repaired.')
        from worker_diagnostics import explain
        if explain(row['technical_reason'])['code'] not in ('PROFILE_MISSING','COLOUR_POLICY_PENDING','ICC_MISMATCH') and row['technical_reason'] not in ('Embedded ICC profile required.','Complete immutable upload receipts required.','Invalid Dropbox file id.'):
            raise ValueError('This failure requires separate repair evidence.')
        record=Preparations(self.connect).read(row['preparation_hash'])
        if not record or record['manifest']['source']!=row['source']:raise ValueError('Repair preparation identity changed.')
        with colour_snapshot(self.connect):repair_evidence(record)  # Exact source, policy, roles and pixel proofs; no completion authority.
        from auto_editions_reset import Reset
        return Reset(self.connect).request(pid,request_id,actor,expected_source=row['source'],expected_checkpoint=(row['preparation_hash'],row['updated_at']))

    def seed(self):
        if not enabled():return
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("""INSERT INTO auto_edition_technical_checks(product_gid,preparation_hash,checkpoint_at)
                SELECT q.product_gid,q.preparation_hash,q.updated_at FROM auto_edition_onboarding q
                JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid
                JOIN auto_edition_preparations p ON p.hash=q.preparation_hash WHERE """+ELIGIBLE+"""
                AND NOT EXISTS(SELECT 1 FROM auto_edition_technical_checks t WHERE t.product_gid=q.product_gid AND t.preparation_hash=q.preparation_hash AND t.checkpoint_at=q.updated_at)
                ORDER BY q.created_at,q.product_gid LIMIT 100 ON CONFLICT DO NOTHING""")

    def claim(self,pid=None):
        if not enabled():return None
        with self.connect() as conn,conn.cursor() as cur:
            from worker_health import control
            if control(cur)['paused']:return None
            cur.execute("""SELECT t.* FROM auto_edition_technical_checks t
                JOIN auto_edition_onboarding q ON q.product_gid=t.product_gid AND q.preparation_hash=t.preparation_hash AND q.updated_at=t.checkpoint_at
                JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid
                JOIN auto_edition_preparations p ON p.hash=q.preparation_hash
                WHERE (t.state='Pending' AND t.retry_at<=now() OR t.state='Processing'
                  AND (t.lease_until<now() OR t.updated_at<now()-interval '5 minutes'))
                AND (%s::text IS NULL OR t.product_gid=%s) AND """+ELIGIBLE+" ORDER BY t.created_at,t.product_gid FOR UPDATE OF t SKIP LOCKED LIMIT 1",(pid,pid))
            row=cur.fetchone()
            if not row:return None
            if row['attempts']>=3:
                cur.execute("UPDATE auto_edition_technical_checks SET state='Failed',reason='Technical verification interrupted three times. Retry verification after checking connectivity.',lease_token=NULL,lease_until=NULL,updated_at=now() WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s",(row['product_gid'],row['preparation_hash'],row['checkpoint_at']))
                return None
            cur.execute("""UPDATE auto_edition_technical_checks SET state='Processing',attempts=attempts+1,
                lease_token=%s,lease_until=now()+interval '90 seconds',updated_at=now()
                WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s RETURNING *""",(str(uuid.uuid4()),row['product_gid'],row['preparation_hash'],row['checkpoint_at']))
            claimed=dict(cur.fetchone())
            from auto_editions_onboarding_store import Queue
            Queue.audit(cur,claimed['product_gid'],ACTOR,'technical_claimed',dict(hash=claimed['preparation_hash'],attempt=claimed['attempts'],lease=str(claimed['lease_token'])))
            return claimed

    def renew(self,job):
        """Only a still-live validation owner can renew; never revive a token."""
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='10s'")
            cur.execute("""UPDATE auto_edition_technical_checks
                SET lease_until=now()+interval '90 seconds',updated_at=now()
                WHERE product_gid=%s AND preparation_hash=%s AND lease_token=%s
                  AND state='Processing' AND lease_until>now() RETURNING product_gid""",
                (job['product_gid'],job['preparation_hash'],str(job['lease_token'])))
            return cur.fetchone() is not None

    @contextmanager
    def heartbeat(self,job):
        stopped=threading.Event()
        def beat():
            while not stopped.wait(30):
                try:
                    if not self.renew(job):return
                except Exception:
                    # The final commit still requires an unexpired owner token.
                    logging.getLogger(__name__).warning('Technical lease renewal unavailable product=%s',job['product_gid'])
        worker=threading.Thread(target=beat,name='technical-lease',daemon=True);worker.start()
        try:yield
        finally:stopped.set();worker.join(timeout=1)

    def run_one(self,assets,*,pid=None,local_root=None,job=None):
        # The authorised technical rollout reuses the existing approved registry
        # even if this worker has no separate colour-registry environment flag.
        with colour_snapshot(self.connect):
            return self._run_one(assets,pid=pid,local_root=local_root,job=job)

    def _run_one(self,assets,*,pid=None,local_root=None,job=None):
        if job is None:
            self.seed();job=self.claim(pid)
        if not job:return None
        with self.heartbeat(job):return self.verify(job,assets,local_root=local_root)

    def verify(self,job,assets,*,local_root=None):
        pid=job['product_gid'];digest=job['preparation_hash']
        from auto_editions_store import Preparations
        started=time.monotonic();last_progress=-float('inf')
        def progress(done=0,total=0,*,force=False):
            nonlocal last_progress
            now=time.monotonic()
            if now-started>MAX_RUN_SECONDS:raise TimeoutError('Technical verification exceeded its bounded run time.')
            if force or now-last_progress>=15:
                if not self.renew(job):raise VerificationOwnershipLost('Verification ownership expired or changed.')
                last_progress=now
        try:
            progress(force=True)
            record=Preparations(self.connect).read(digest)
            if not record:raise ValueError('Retained preparation is missing. Restore its package before retrying.')
            from auto_editions_bulk import evidence,validate_files,inspect_asset
            from auto_editions_cloud import DropboxAssets
            m=record['manifest'];ae.validate_manifest(m)
            # Missing receipts may be recovered only from actual immutable cloud
            # identities, followed by byte/ICC verification. Never invent a receipt.
            original=dict(record)
            try:evidence(record)
            except ValueError as error:
                if str(error)!='Complete immutable upload receipts required.':raise
                # Preserve all old records; only a missing/incomplete receipt can
                # be repaired by metadata lookup. Other checks still fail below.
                receipts=[]
                for asset in [m['master'],*m['patches'].values()]:
                    progress(len(receipts),len(m['patches'])+1)
                    # The source metadata helper accepts immutable IDs only.
                    # Missing receipts require a bounded canonical package path
                    # lookup, followed by the normal byte/profile validation.
                    destination=DropboxAssets.path(digest,asset['name'])
                    client=assets.integration.team_space_client(assets.token)
                    meta=assets.integration._metadata_to_dict(client.files_get_metadata(destination))
                    if (meta.get('path_display') or meta.get('path_lower') or '').lower()!=destination.lower():
                        raise ValueError('Recovered upload receipt path differs from the retained package.')
                    receipts.append(dict(name=asset['name'],file_id=meta['id'],revision=meta['rev'],bytes=meta['size']))
                record={**record,'receipts':dict(preparation_hash=digest,assets=receipts)}
                evidence(record)
            value=certificate(record)
            expected=((m.get('colour_evidence') or {}).get('icc_sha256') or (value.get('colour_policy') or {}).get('icc_sha256'))
            if local_root is None:validate_files(record,assets,expected_icc=expected,progress=progress)
            else:
                # Import already published and checked these exact local bytes.
                # Reuse them; never re-download freshly imported full-size PNGs.
                def fetch(_,asset,dest):
                    import shutil
                    shutil.copyfile(Path(local_root)/asset['name'],dest)
                import tempfile
                with tempfile.TemporaryDirectory(prefix='sc-technical-') as folder:
                    r=m['number_region'];profile=None
                    for index,asset in enumerate([m['master'],*m['patches'].values()]):
                        progress(index,len(m['patches'])+1)
                        icc=inspect_asset(Path(folder),asset,m['dimensions'] if asset==m['master'] else [r[2]-r[0],r[3]-r[1]],fetch,digest,record['receipts'],expected)
                        if profile is not None and profile!=icc:raise ValueError('ICC profiles differ.')
                        profile=icc;(Path(folder)/asset['name']).unlink()
            # Fetch current source immediately before the short fenced commit.
            progress(force=True)
            meta=assets.integration.psd_open_metadata(assets.token,m['source']['file_id'],include_preview=False)
            import psd_directory
            from product_upload_mapping import approved_upload_source
            if (not (psd_directory.approved_file(meta) or approved_upload_source(self.connect,pid,meta))
                    or ae.source_identity(pid,meta)!=m['source']):
                raise ValueError('Source changed. Prepare the current mapped PSD before retrying.')
            value=certificate(record)
            progress(force=True)
            # Retry only a rolled-back short commit. Recheck all ownership,
            # mapping and evidence fences without downloading the package again.
            for attempt in range(3):
                try:
                    return self.commit(job,record,original,value)
                except Exception as error:
                    if getattr(error,'sqlstate',None) not in RETRYABLE_SQL or attempt == 2:
                        raise
                    time.sleep(0.25 * (attempt+1))
                    progress(force=True)
        except VerificationOwnershipLost:
            return 'Superseded'
        except Exception as error:
            logging.getLogger(__name__).exception('technical_completion_failed product=%s hash=%s',pid,digest)
            # Only connection/rate-limit failures retry; validation never becomes success.
            from worker_diagnostics import explain
            detail=explain(str(error))
            import requests
            transient=(detail.get('code') in ('CONNECTION_INTERRUPTED','DOWNLOAD_INTERRUPTED','UPLOAD_INTERRUPTED')
                or isinstance(error,(TimeoutError,ConnectionError,requests.Timeout,requests.ConnectionError))
                or getattr(getattr(error,'response',None),'status_code',None) in (408,429,500,502,503,504)
                or getattr(error,'sqlstate',None) in RETRYABLE_SQL)
            reason = LOCK_FAILURE if getattr(error,'sqlstate',None) in RETRYABLE_SQL else UNAVAILABLE
            self.fail(job,str(error) if isinstance(error,ValueError) else reason,transient)
            return 'Pending' if transient and job['attempts']<3 else 'Failed'

    def commit(self,job,record,original,value):
        pid=job['product_gid'];digest=job['preparation_hash']
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='2s'")
            # Take the write lock before locking any row. Queue claimers take
            # SHARE ROW EXCLUSIVE first and otherwise deadlock on our row.
            cur.execute('LOCK TABLE auto_edition_onboarding IN ROW EXCLUSIVE MODE')
            cur.execute('SELECT edition_total FROM edition_products WHERE shopify_product_gid=%s FOR SHARE',(pid,));products=cur.fetchall()
            cur.execute('SELECT dropbox_file_id FROM product_psd_mappings WHERE shopify_product_gid=%s FOR SHARE',(pid,));mapping=cur.fetchone()
            cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,));q=cur.fetchone()
            cur.execute('SELECT * FROM auto_edition_technical_checks WHERE product_gid=%s AND preparation_hash=%s AND lease_token=%s AND state=\'Processing\' AND lease_until>now() FOR UPDATE',(pid,digest,str(job['lease_token'])));owned=cur.fetchone()
            if not owned:return 'Superseded'
            if (not q or q['status'] not in ('Blocked','Awaiting preparation') or q['preparation_hash']!=digest or q['source']!=record['manifest']['source']
                    or q['updated_at']!=job['checkpoint_at'] or not mapping or mapping['dropbox_file_id']!=q['file_id'] or q['priority']<=0
                    or len(products)!=1 or products[0]['edition_total']!=record['manifest']['edition_total']
                    or (q.get('replacement') or {}).get('stage') in ('Discovering','Queued','Preparing','Failed')
                    or (q.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed')):
                self.terminal(cur,job,'Superseded','Preparation, mapping, reset or queue state changed.');return 'Superseded'
            cur.execute('SELECT * FROM auto_edition_preparations WHERE hash=%s FOR UPDATE',(digest,));fresh=cur.fetchone()
            if not fresh or any(fresh[k]!=original[k] for k in ('manifest','proofs','receipts')):raise ValueError('Preparation evidence changed during verification.')
            with colour_snapshot(self.connect):
                certificate(record)  # Fresh policy check inside the final fence.
            cur.execute('LOCK TABLE auto_edition_layouts IN SHARE ROW EXCLUSIVE MODE')
            cur.execute('SELECT * FROM auto_edition_layouts WHERE product_gid=%s',(pid,));layouts=cur.fetchall()
            if any(l['preparation_hash']!=digest for l in layouts):
                with colour_snapshot(self.connect):
                    layouts=supersede_replaced_test_layout(cur,q,record,layouts,value)
            old=next((l for l in layouts if l['variant_id']=='*'),None)
            if old:
                if old['approval'].get('allocation_ids') is not None:raise ValueError('Restricted TEST layout retained. Explicit scope correction is required; its allowlist was not broadened.')
                if ae.status(record['manifest'],old['approval'])!='TEST READY':raise ValueError('Existing layout is restricted or invalid. Repair it explicitly.')
            elif layouts:raise ValueError('Restricted variant layout retained. Explicit scope correction is required.')
            else:
                cur.execute("INSERT INTO auto_edition_layouts(product_gid,variant_id,preparation_hash,approval) VALUES(%s,'*',%s,%s::jsonb)",(pid,digest,json.dumps(value)))
            if record['receipts']!=original['receipts']:
                cur.execute('UPDATE auto_edition_preparations SET receipts=%s::jsonb WHERE hash=%s',(json.dumps(record['receipts']),digest))
                from auto_editions_onboarding_store import Queue
                Queue.audit(cur,pid,ACTOR,'technical_receipts_recovered',dict(hash=digest,previous=original['receipts'],verified=record['receipts']))
            cur.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready',reason='',updated_at=now() WHERE product_gid=%s",(pid,))
            self.terminal(cur,job,'Succeeded','Required technical checks and immutable cloud receipts verified.')
            from auto_editions_onboarding_store import Queue
            Queue.audit(cur,pid,ACTOR,'technical_cloud_ready',dict(hash=digest,method=METHOD,evidence_hash=value['evidence_hash'],test_only=True))
            return 'Cloud Ready'

    @staticmethod
    def terminal(cur,job,state,reason):
        cur.execute("""UPDATE auto_edition_technical_checks SET state=%s,reason=%s,lease_token=NULL,lease_until=NULL,updated_at=now()
            WHERE product_gid=%s AND preparation_hash=%s AND lease_token=%s
            AND state='Processing' AND lease_until>now()""",(state,reason[:500],job['product_gid'],job['preparation_hash'],str(job['lease_token'])))

    def fail(self,job,reason,transient=False):
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("SELECT 1 FROM auto_edition_technical_checks WHERE product_gid=%s AND preparation_hash=%s AND lease_token=%s AND state='Processing' AND lease_until>now() FOR UPDATE",(job['product_gid'],job['preparation_hash'],str(job['lease_token'])))
            if not cur.fetchone():return
            self.terminal(cur,job,'Pending' if transient and job['attempts']<3 else 'Failed',reason)
            cur.execute("UPDATE auto_edition_technical_checks SET retry_at=now()+interval '60 seconds' WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s AND state='Pending'",(job['product_gid'],job['preparation_hash'],job['checkpoint_at']))
            from auto_editions_onboarding_store import Queue
            Queue.audit(cur,job['product_gid'],ACTOR,'technical_verification_failed',dict(hash=job['preparation_hash'],attempt=job['attempts'],reason=reason[:500],retrying=transient and job['attempts']<3))

    def retry(self,pid,actor,*,recovery=None):
        if not actor:raise PermissionError('Identified administrator required.')
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT edition_total FROM edition_products WHERE shopify_product_gid=%s FOR SHARE',(pid,));products=cur.fetchall()
            cur.execute('SELECT dropbox_file_id FROM product_psd_mappings WHERE shopify_product_gid=%s FOR SHARE',(pid,));mapping=cur.fetchone()
            cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,));q=cur.fetchone()
            if not q or not q.get('preparation_hash'):return False
            if q['status'] not in ('Blocked','Awaiting preparation') or q['priority']<=0 or (q.get('replacement') or {}).get('stage') in ('Discovering','Queued','Preparing') or (q.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed'):
                raise ValueError('Active, completed, reset or deliberately deferred preparation is protected.')
            cur.execute('SELECT manifest FROM auto_edition_preparations WHERE hash=%s',(q['preparation_hash'],));prepared=cur.fetchone()
            if (not mapping or mapping['dropbox_file_id']!=q['file_id'] or not prepared or q['source']!=prepared['manifest']['source']
                    or len(products)!=1 or products[0]['edition_total']!=prepared['manifest']['edition_total']):
                raise ValueError('Mapping, source or edition limit changed. Repair the current preparation before retrying verification.')
            cur.execute('SELECT state,attempts,reason,updated_at FROM auto_edition_technical_checks WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s FOR UPDATE',(pid,q['preparation_hash'],q['updated_at']));job=cur.fetchone()
            if recovery is not None:
                from datetime import datetime, timezone
                from auto_editions_repair import latest
                from worker_health import control
                from product_upload_mapping_hold import held
                from recovery_companion import CONTROL
                cur.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',(CONTROL,))
                if (not enabled() or (cur.fetchone() or {}).get('value',True) is not True
                        or control(cur)['paused'] or held(cur,pid,q['file_id'])
                        or q['status']!='Blocked' or q.get('reason')!='Technical verification pending.'
                        or q['updated_at']!=datetime.fromisoformat(recovery['updated'])
                        or (q.get('replacement') or {}).get('manual_required')
                        or (q.get('replacement') or {}).get('stage') not in (None,'Complete')
                        or q.get('lease_until') and q['lease_until']>datetime.now(timezone.utc)
                        or not job or job['state']!='Failed' or job['attempts']!=3
                        or job['reason'] not in (UNAVAILABLE,LOCK_FAILURE)
                        or job['updated_at']!=datetime.fromisoformat(recovery['technical_at'])):
                    return False
                prior=latest(cur,pid)
                detail=(prior or {}).get('detail') or {}
                if (detail.get('state')!='Needs help' or detail.get('file_id')!=q['file_id']
                        or detail.get('source')!=q['source'] or detail.get('jpg_blocked')
                        or detail.get('changed_at')!=recovery.get('repair_at')):
                    return False
                cur.execute('''SELECT 1 FROM auto_edition_onboarding_audit WHERE product_gid=%s
                    AND event='technical_retry' AND detail->>'hash'=%s AND detail->>'recovery_at'=%s''',
                    (pid,q['preparation_hash'],recovery['updated']))
                if cur.fetchone():return False
                detail.update(state='Waiting',message='Rechecking the retained package after a cloud verification failure.',
                              changed_at=datetime.now(timezone.utc).isoformat(),technical_retry_hash=q['preparation_hash'])
                detail.pop('next_check',None)
                cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',
                            (json.dumps(detail),prior['id']))
            if not job or job['state'] not in ('Failed','Pending','Processing'):raise ValueError('This technical checkpoint cannot be retried. Inspect its current preparation state.')
            cur.execute("""UPDATE auto_edition_technical_checks SET state='Pending',attempts=0,reason='',retry_at=now(),updated_at=now()
                WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s AND state='Failed' RETURNING product_gid""",(pid,q['preparation_hash'],q['updated_at']))
            if cur.fetchone():
                from auto_editions_onboarding_store import Queue
                Queue.audit(cur,pid,actor,'technical_retry',dict(hash=q['preparation_hash'],
                    **({'recovery_at':recovery['updated']} if recovery is not None else {})))
            return True
