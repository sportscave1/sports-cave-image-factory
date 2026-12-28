"""Bounded, read-only companion checkpoints for the shared cached header feed."""
import logging
from datetime import datetime

LOG = logging.getLogger(__name__)
SQL = """WITH latest_repairs AS MATERIALIZED (
 SELECT a.product_gid,a.detail,a.created_at
 FROM auto_edition_onboarding_audit a
 JOIN (SELECT max(id) AS id FROM auto_edition_onboarding_audit
       WHERE event='edition_repair_request' GROUP BY product_gid) latest
 ON latest.id=a.id
), summary AS (
 SELECT count(*) FILTER (WHERE (status='Awaiting preparation' AND priority>0
   OR to_jsonb(auto_edition_onboarding)->'replacement'->>'stage'='Queued'
   OR r.detail->>'state'
     IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing'))
   AND COALESCE(to_jsonb(auto_edition_onboarding)->'reset_cancellation'->>'stage','') NOT IN ('Cancelling','Confirmed')) AS waiting
 FROM auto_edition_onboarding LEFT JOIN latest_repairs r USING(product_gid)
), recent AS (
 SELECT q.product_gid,q.status,q.reason,q.updated_at,q.priority,q.lease_until,q.preparation_hash,
   to_jsonb(q)->'replacement'->>'stage' AS replacement_stage,
   to_jsonb(q)->'replacement'->'previous'->>'preparation_hash' AS previous_hash,
   to_jsonb(q)->'replacement'->>'manual_required'='true' AS replacement_manual,
   to_jsonb(q)->'reset_cancellation'->>'stage' AS cancellation_stage,
   r.detail->>'state' AS repair_state,
   r.detail AS repair_detail,r.created_at AS repair_created,
   r.detail->>'jpg_preparation_hash' AS jpg_preparation_hash
 FROM auto_edition_onboarding q LEFT JOIN latest_repairs r USING(product_gid)
 ORDER BY CASE WHEN status='Preparing' OR to_jsonb(q)->'replacement'->>'stage'='Preparing' THEN 0
   WHEN status='Blocked' AND q.reason='Technical verification pending.' AND q.priority>0
     AND EXISTS (SELECT 1 FROM auto_edition_technical_checks tc WHERE tc.product_gid=q.product_gid
       AND tc.preparation_hash=q.preparation_hash AND tc.checkpoint_at=q.updated_at
       AND tc.state IN ('Pending','Processing')) THEN 0
   WHEN status='Awaiting preparation' AND priority>0 OR to_jsonb(q)->'replacement'->>'stage' IN ('Queued','Discovering')
     OR r.detail->>'state'
       IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing') THEN 1 ELSE 2 END,
   CASE WHEN status='Awaiting preparation' THEN priority END DESC,
   GREATEST(q.updated_at,r.created_at) DESC,product_gid
 LIMIT 10
)
SELECT summary.waiting,
 COALESCE((SELECT (detail->>'paused')::boolean FROM auto_edition_onboarding_audit
   WHERE product_gid='auto-editions-worker-control' AND event IN ('worker_paused','worker_resumed')
   ORDER BY created_at DESC,id DESC LIMIT 1),false) AS paused,
 EXISTS(SELECT 1 FROM auto_edition_preparation_hosts
   WHERE revoked_at IS NULL AND expires_at>now()
     AND last_seen_at>now()-interval '150 seconds') AS online,
 recent.*,
 CASE WHEN recent.status='Preparing' AND recent.reason='Preparing' THEN
   (SELECT floor(extract(epoch FROM now()-a.created_at)/60)::int
    FROM auto_edition_onboarding_audit a WHERE a.product_gid=recent.product_gid AND a.event='claimed'
    ORDER BY a.id DESC LIMIT 1) END AS elapsed_minutes,
 t.state AS technical_state,
 (to_jsonb(t)->>'attempts')::int AS verification_attempts,
 to_jsonb(t)->>'updated_at' AS verification_updated,
 (SELECT product_title FROM edition_products p
   WHERE p.shopify_product_gid=recent.product_gid LIMIT 1) AS title,
 recent.lease_until>now() AS lease_valid
 FROM summary LEFT JOIN recent ON true
 LEFT JOIN auto_edition_technical_checks t ON t.product_gid=recent.product_gid
   AND t.preparation_hash=recent.preparation_hash AND t.checkpoint_at=recent.updated_at"""


def _verification_after_repair(row):
    """Only the exact hash/checkpoint check can displace an older PSD diagnosis."""
    detail = row.get('repair_detail') or {}
    if (row.get('technical_state') not in ('Pending', 'Processing')
            or not row.get('preparation_hash') or row['priority'] <= 0 or row['paused']
            or row.get('replacement_stage') not in (None, 'Complete')
            or row.get('replacement_manual') or _current_jpg_hold(row)):
        return False
    try:
        changed = datetime.fromisoformat(detail.get('changed_at'))
        return changed.tzinfo is not None and changed < row['updated_at']
    except (TypeError, ValueError, OverflowError):
        return False


def _current_jpg_hold(row):
    """Only retire a JPG warning proven to refer to the replaced package."""
    detail = row.get('repair_detail') or {}
    if not detail.get('jpg_blocked'):
        return False
    previous = detail.get('jpg_preparation_hash')
    return not (row.get('replacement_stage') == 'Complete' and previous
                and row.get('preparation_hash') and previous != row['preparation_hash']
                and row.get('previous_hash') == previous)


def _failed_handoff_reason(row, detail):
    """Use the failed preparation itself, never a generated Codex report, for this handoff."""
    source = row.get('source')
    if (row.get('status') not in ('Needs PSD Repair', 'Blocked') or not row.get('reason')
            or row.get('preparation_hash') or row.get('technical_state') or row.get('replacement_stage')
            or row.get('cancellation_stage') or detail.get('jpg_blocked') or not detail.get('handoff_message')
            or detail.get('message') != detail['handoff_message']
            or not isinstance(source, dict) or source != detail.get('source')
            or not source.get('revision') or not source.get('content_hash')
            or not row.get('file_id') or not row.get('product_gid')
            or not (row['product_gid'] == detail.get('product_gid') == source.get('product_gid'))
            or not (row['file_id'] == detail.get('file_id') == source.get('file_id'))):
        return None
    try:
        started = datetime.fromisoformat(detail.get('handoff_started'))
        if row['updated_at'] <= started <= datetime.fromisoformat(detail.get('changed_at')):
            return row['reason']  # Still screened by prompt_fields on signed dispatch.
    except (TypeError, ValueError):
        pass
    return None


def snapshot(connect, *, recovery_ids=None):
    from companion_read_connection import read_connection
    from auto_editions_repair import number_layer_failure, superseded_by_ready
    try:
        with read_connection(connect) as conn, conn.cursor() as cur:
            if recovery_ids is None:
                cur.execute(SQL)
            else:
                # Keep unresolved incidents visible even after the top ten move on.
                sql = SQL.replace("ORDER BY CASE WHEN status=", "ORDER BY (q.product_gid=ANY(%s::text[])) DESC, CASE WHEN status=")
                sql = sql.replace('SELECT q.product_gid,q.status,', """SELECT q.product_gid,q.source,q.file_id,
                    to_jsonb(q)->'replacement' AS replacement,to_jsonb(q)->'reset_cancellation' AS reset_cancellation,q.status,""")
                sql = sql.replace('t.state AS technical_state,', '''t.state AS technical_state,
                    CASE WHEN t.state='Failed' THEN left(to_jsonb(t)->>'reason',500) END AS technical_reason,''')
                cur.execute(sql.replace("LIMIT 10", "LIMIT 80"), (recovery_ids,))
            rows = cur.fetchall()
        first = rows[0]
        jobs = []
        for row in rows:
            if not row.get('product_gid'):
                continue
            status = row['status']
            retry = 0
            notice_at = row['updated_at'].isoformat()
            repair_state=row.get('repair_state')
            verifying = status == 'Blocked' and row.get('reason') == 'Technical verification pending.'
            if verifying and repair_state == 'Needs help' and _verification_after_repair(row):
                repair_state = None
            if superseded_by_ready(dict(status=status,preparation_hash=row.get('preparation_hash'),
                    checkpoint_at=row.get('updated_at')),row.get('repair_detail')):
                repair_state=None
            active = status == 'Preparing' or row.get('replacement_stage') == 'Preparing'
            waiting = status == 'Awaiting preparation' and row['priority'] > 0 or row.get('replacement_stage') == 'Queued'
            if row.get('cancellation_stage') in ('Cancelling', 'Confirmed'):
                state, label = 'pending', 'Cancelling · waiting for safe stop'
            elif active:
                state = 'running'
                stage = row.get('reason')
                label = {'Claimed':'Preparing Photoshop','Photoshop':'Photoshop','Preparing':'Preparing','Uploading':'Transferring package','Validating':'Validating package','Publishing':'Publishing prepared assets','Verifying':'Verifying preparation','Recovering':'Recovering retained package'}.get(stage,'Preparing')
                if stage=='Preparing':
                    minutes=row.get('elapsed_minutes')
                    label='Preparing edition artwork'
                    if minutes and minutes>0:
                        label+=f' · {minutes} min elapsed'
                if not row.get('lease_valid'):
                    label = 'Recovering · preparation lease expired'
            elif verifying and row.get('technical_state') != 'Failed' and repair_state != 'Needs help':
                state,label='running','Verifying preparation'
                attempts = row.get('verification_attempts') or 0
                if row.get('technical_state') == 'Pending' and attempts:
                    retry, label = attempts, 'Cloud verification · retry scheduled'
                elif row.get('technical_state') == 'Processing' and attempts > 1:
                    retry, label = attempts - 1, 'Retrying cloud verification'
            elif status=='Cloud Ready' and repair_state in ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing'):
                state='waiting'
                label='Generating order JPGs' if row.get('preparation_hash') and row.get('jpg_preparation_hash')==row['preparation_hash'] else 'Preparation ready · order JPGs queued'
            elif repair_state in ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing'):
                repair=repair_state
                state='running' if repair=='Codex repairing' else 'waiting'
                label={'Queued':'Repair queued','Diagnosing':'Diagnosing repair','Waiting':'Repair in progress',
                    'Codex queued':'Queued for Companion repair','Codex repairing':'Companion repairing PSD'}[repair]
            elif repair_state=='Needs help':
                state,label='failed','Repair needs attention'
                detail = row.get('repair_detail') or {}
                notice_at = detail.get('changed_at') or notice_at
                if status == 'Cloud Ready' and detail.get('jpg_blocked'):
                    label = 'PSD verified · order JPG needs review'
            elif row.get('replacement_stage') == 'Discovering':
                state, label = 'pending', 'Checking replacement source'
            elif row.get('replacement_stage') == 'Failed':
                state, label = 'failed', 'Replacement needs attention'
            elif waiting:
                state, label = 'waiting', 'Queued for preparation'
            elif status == 'Cloud Ready':
                state, label = 'complete', 'Cloud Ready'
            elif status == 'Awaiting preparation':
                state, label = 'pending', 'Deferred'
            elif verifying and row.get('technical_state') == 'Failed':
                state, label = 'failed', 'Cloud verification failed'
                notice_at = row.get('verification_updated') or notice_at
            else:
                from recovery_signals import busy_inspection
                state = 'failed'
                label = ('Photoshop busy before inspection' if busy_inspection(row.get('reason'))
                         else 'Preparation needs attention')
            # The Edition Companion owns source diagnosis. Keep the general
            # monitor from launching a parallel repair for the same PSD.
            number_review = state == 'failed' and number_layer_failure(row)
            if number_review and not repair_state:
                label = 'Edition number needs PSD review'
            jobs.append(dict(id=row['product_gid'],title=row.get('title') or 'Edition artwork',
                state=state,label=label,updated_at=row['updated_at'].isoformat(),percent=100 if state=='complete' else 0,estimated=False))
            if retry:
                jobs[-1]['verification_retry'] = retry
            if state == 'failed':
                jobs[-1]['notice_at'] = notice_at
            if recovery_ids is not None:
                # A failed check leaves the original import reason on the queue.
                reason = row.get('reason') or ''
                if verifying and row.get('technical_state') == 'Failed':
                    reason = 'Technical verification failed.' if state == 'failed' else ''
                if state == 'failed':
                    detail = row.get('repair_detail') or {}
                    from auto_editions_role_evidence import reviewed_checkpoint
                    if not repair_state and reviewed_checkpoint(row):
                        jobs[-1].update(reviewed_roles=True, lease_valid=bool(row.get('lease_valid')))
                    reasons = [reason, row.get('technical_reason')]
                    if verifying and row.get('technical_state')=='Failed':
                        from auto_editions_technical import UNAVAILABLE, LOCK_FAILURE
                        if (repair_state=='Needs help' and row.get('technical_reason') in (UNAVAILABLE, LOCK_FAILURE)
                                and row.get('verification_attempts')==3 and row.get('verification_updated')
                                and detail.get('changed_at') and not detail.get('technical_retry_hash')
                                and not row.get('replacement_manual') and not detail.get('jpg_blocked')):
                            jobs[-1].update(technical_at=row['verification_updated'],repair_at=detail['changed_at'])
                            jobs[-1]['label']='Cloud verification needs attention'
                    if repair_state == 'Needs help':
                        reasons.append(detail.get('message'))
                        if isinstance(detail.get('jpg_blocked'), dict):
                            reasons.extend(list(detail['jpg_blocked'].values())[:2])
                        if row.get('repair_created'):
                            jobs[-1]['observed_failure'] = max(row['updated_at'], row['repair_created']).isoformat()
                    # The detector may use several historical signals. Display only the current issue.
                    message = None
                    if repair_state == 'Needs help':
                        message = _failed_handoff_reason(row, detail) or detail.get('message')
                        # A separate repair failure can supersede the original layer error.
                        if message and message != reason:
                            number_review = False
                    jobs[-1]['failure'] = message or row.get('technical_reason') or reason or jobs[-1]['label']
                    reason = ' '.join(str(r)[:500] for r in reasons if r)
                unreviewed_number = number_review and not jobs[-1].get('reviewed_roles')
                jobs[-1].update(detail=reason, repair=repair_state,
                                manual=_current_jpg_hold(row) or unreviewed_number)
        return dict(enabled=not first['paused'],online=bool(first['online']),waiting=first['waiting'],jobs=jobs)
    except Exception:
        # Do not take down the other companions or publish database error text.
        LOG.warning('Auto Editions header snapshot unavailable')
        return dict(enabled=True,online=False,waiting=0,jobs=[],unavailable=True)
