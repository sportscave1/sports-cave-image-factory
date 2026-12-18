"""Bounded, read-only companion checkpoints for the shared cached header feed."""
import logging

LOG = logging.getLogger(__name__)
SQL = """WITH latest_repairs AS MATERIALIZED (
 SELECT a.product_gid,a.detail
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
   to_jsonb(q)->'reset_cancellation'->>'stage' AS cancellation_stage,
   r.detail->>'state' AS repair_state,
   r.detail AS repair_detail,
   r.detail->>'jpg_preparation_hash' AS jpg_preparation_hash
 FROM auto_edition_onboarding q LEFT JOIN latest_repairs r USING(product_gid)
 ORDER BY CASE WHEN status='Preparing' OR to_jsonb(q)->'replacement'->>'stage'='Preparing' THEN 0
   WHEN status='Awaiting preparation' AND priority>0 OR to_jsonb(q)->'replacement'->>'stage' IN ('Queued','Discovering')
     OR r.detail->>'state'
       IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing') THEN 1 ELSE 2 END,
   CASE WHEN status='Awaiting preparation' THEN priority END DESC,
   updated_at DESC,product_gid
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
 (SELECT t.state FROM auto_edition_technical_checks t WHERE t.product_gid=recent.product_gid
    AND t.preparation_hash=recent.preparation_hash AND t.checkpoint_at=recent.updated_at) AS technical_state,
 (SELECT product_title FROM edition_products p
   WHERE p.shopify_product_gid=recent.product_gid LIMIT 1) AS title,
 recent.lease_until>now() AS lease_valid
 FROM summary LEFT JOIN recent ON true"""


def snapshot(connect, *, recovery_ids=None):
    from companion_read_connection import read_connection
    from auto_editions_repair import superseded_by_ready
    try:
        with read_connection(connect) as conn, conn.cursor() as cur:
            if recovery_ids is None:
                cur.execute(SQL)
            else:
                # Keep unresolved incidents visible even after the top ten move on.
                sql = SQL.replace("ORDER BY CASE WHEN status=", "ORDER BY (q.product_gid=ANY(%s::text[])) DESC, CASE WHEN status=")
                cur.execute(sql.replace("LIMIT 10", "LIMIT 80"), (recovery_ids,))
            rows = cur.fetchall()
        first = rows[0]
        jobs = []
        for row in rows:
            if not row.get('product_gid'):
                continue
            status = row['status']
            repair_state=row.get('repair_state')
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
            elif status=='Blocked' and row.get('reason')=='Technical verification pending.' and row.get('technical_state')!='Failed' and row.get('repair_state')!='Needs help':
                state,label='running','Verifying preparation'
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
            else:
                state, label = 'failed', 'Preparation needs attention'
            jobs.append(dict(id=row['product_gid'],title=row.get('title') or 'Edition artwork',
                state=state,label=label,updated_at=row['updated_at'].isoformat(),percent=100 if state=='complete' else 0,estimated=False))
            if recovery_ids is not None:
                jobs[-1].update(detail=row.get('reason') or '', repair=repair_state,
                                manual=bool((row.get('repair_detail') or {}).get('jpg_blocked')))
        return dict(enabled=not first['paused'],online=bool(first['online']),waiting=first['waiting'],jobs=jobs)
    except Exception:
        # Do not take down the other companions or publish database error text.
        LOG.warning('Auto Editions header snapshot unavailable')
        return dict(enabled=True,online=False,waiting=0,jobs=[],unavailable=True)
