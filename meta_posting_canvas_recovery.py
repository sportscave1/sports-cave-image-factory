"""Recover a lost Canvas acknowledgement using GETs and a guarded ledger update.

This operator tool never creates Meta objects. A preview is the default; applying
requires its exact plan hash. The normal companion resumes the unchanged run.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID

from meta_posting_recovery import KEY, verify_resume_objects


class CanvasRecoveryRefused(ValueError):
    pass


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _snapshot(row):
    return {key: row.get(key) for key in (
        'submission_id', 'request_fingerprint', 'status', 'campaign_id', 'adset_id',
        'lease_token', 'lease_expires_at', 'updated_at', 'ad_results',
    )}


def _inactive(row, now):
    if row.get('status') in ('COMPLETE', 'ABANDONED_EXTERNALLY'):
        raise CanvasRecoveryRefused('This run is already terminal; it was not changed.')
    expiry = row.get('lease_expires_at')
    if expiry:
        expiry = datetime.fromisoformat(str(expiry).replace('Z', '+00:00'))
        if expiry.tzinfo is None or expiry > now:
            raise CanvasRecoveryRefused('A Posting lease may still be active.')


def _body_ids(canvas):
    body = canvas.get('body_elements')
    if isinstance(body, dict):
        if body.get('paging'):
            raise CanvasRecoveryRefused('The Canvas body is paginated or incomplete.')
        body = body.get('data')
    if not isinstance(body, (list, tuple)) or not body:
        raise CanvasRecoveryRefused('Meta did not expose the exact Canvas body IDs.')
    if any(not isinstance(item, (str, dict)) for item in body):
        raise CanvasRecoveryRefused('Meta returned an unsupported Canvas body.')
    ids = [str(item.get('id') or '') if isinstance(item, dict) else item for item in body]
    if not all(ids):
        raise CanvasRecoveryRefused('Meta omitted a Canvas body ID.')
    return ids


def plan_recovery(row, client, *, now=None):
    """Require exact persisted operation inputs and independent Meta evidence."""
    now = now or datetime.now(timezone.utc)
    identity = str(UUID(str(row.get('submission_id'))))
    _inactive(row, now)
    ads = row.get('ad_results') or []
    if len(ads) != 2 or any(ad.get('expected_ad_count') != 2 for ad in ads):
        raise CanvasRecoveryRefused('This tool requires an explicit two-ad run.')
    journal = ads[0].get(KEY) or {}
    pending = [(key, entry) for key, entry in journal.items() if entry.get('state') == 'pending']
    if len(pending) != 1 or pending[0][1].get('operation') != 'create_canvas':
        raise CanvasRecoveryRefused('Exactly one pending create_canvas operation is required.')
    operation_key, operation = pending[0]
    route = operation.get('route')
    if not isinstance(route, int) or isinstance(route, bool) or route not in (1, 2):
        raise CanvasRecoveryRefused('The saved route is invalid.')
    target = ads[route - 1]
    if target.get('meta_ad_id') or target.get('meta_instant_experience_id'):
        raise CanvasRecoveryRefused('The pending route already has a Canvas or Ad ID.')
    name = str(target.get('instant_experience_name') or '')
    if not target.get('ad_name') or name != target['ad_name'] + ' | Storefront':
        raise CanvasRecoveryRefused('The exact saved Canvas name is unavailable.')
    expected = [str(target.get(field) or '') for field in (
        'meta_canvas_photo_element_id', 'meta_canvas_product_element_id',
        'meta_canvas_footer_element_id',
    )]
    if not all(expected) or len(set(expected)) != 3 or not target.get('meta_canvas_button_element_id'):
        raise CanvasRecoveryRefused('The original route element receipts are incomplete.')
    digest = _hash([route, 'create_canvas', [], {'name': name, 'body_element_ids': expected}])
    if operation_key != digest:
        raise CanvasRecoveryRefused('The saved write intent does not match the original route inputs.')

    # Ownership and PAUSED parent checks are the same checks used by Posting.
    verify_resume_objects(client, row)
    confirmed = []
    for ad in ads:
        if not ad.get('meta_ad_id'):
            continue
        actual = client.ad(ad['meta_ad_id'])
        if (str(actual.get('id') or '') != str(ad['meta_ad_id'])
                or actual.get('configured_status') != 'PAUSED'
                or str(actual.get('adset_id') or '') != str(row.get('adset_id') or '')):
            raise CanvasRecoveryRefused('The already-created ad could not be verified PAUSED in this ad set.')
        confirmed.append(str(ad['meta_ad_id']))
    if len(confirmed) != 1:
        raise CanvasRecoveryRefused('Exactly one existing PAUSED ad must be verified.')
    candidates = list(client.find_canvases_by_name(name))
    matches = set()
    for candidate in candidates:
        canvas_id = str(candidate.get('id') or '')
        if not canvas_id:
            raise CanvasRecoveryRefused('Meta omitted a candidate Canvas ID.')
        canvas = client.instant_experience(canvas_id)
        if str(canvas.get('id') or '') != canvas_id or canvas.get('name') != name:
            raise CanvasRecoveryRefused('Meta returned a different Canvas identity.')
        if canvas.get('is_published') is True and _body_ids(canvas) == expected:
            matches.add(canvas_id)
    if len(matches) != 1:
        raise CanvasRecoveryRefused('Meta did not return one unique Canvas with the exact original body IDs; no write was repeated.')
    canvas_id = next(iter(matches))
    plan = dict(submission_id=identity, route=route, operation_key=operation_key,
                canvas_id=canvas_id, canvas_name=name, body_element_ids=expected,
                existing_paused_ad_ids=confirmed, snapshot_hash=_hash(_snapshot(row)))
    plan['plan_hash'] = _hash(plan)
    return plan


def apply_recovery(connect, plan, *, expected_plan):
    """Change only the verified intent, with a retained before-image and fencing."""
    if plan.get('plan_hash') != expected_plan or _hash({k:v for k,v in plan.items() if k != 'plan_hash'}) != expected_plan:
        raise CanvasRecoveryRefused('The preview plan changed; inspect a fresh preview.')
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute("SELECT 1 FROM app_settings WHERE key='design_publish_ad:lease' AND updated_at>now()-interval '10 minutes'")
        if cur.fetchone():
            raise CanvasRecoveryRefused('The companion is finishing a step; no ledger was changed.')
        cur.execute('SELECT * FROM meta_posting_submissions WHERE submission_id=%s::uuid FOR UPDATE',
                    (plan['submission_id'],))
        row = dict(cur.fetchone() or {})
        _inactive(row, datetime.now(timezone.utc))
        if _hash(_snapshot(row)) != plan['snapshot_hash']:
            raise CanvasRecoveryRefused('Posting changed after the preview; no ledger was changed.')
        updated = deepcopy(row['ad_results'])
        entry = updated[0][KEY][plan['operation_key']]
        entry.update(state='complete', result=plan['canvas_id'],
                     reconciliation={'plan_hash':expected_plan, 'source':'Meta GET with exact body IDs'})
        audit = dict(plan=plan, before=_snapshot(row), applied_at=datetime.now(timezone.utc).isoformat())
        cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
            ON CONFLICT DO NOTHING RETURNING key''',
                    ('meta_posting_canvas_recovery:'+plan['submission_id']+':'+plan['operation_key'], json.dumps(audit, default=str)))
        if not cur.fetchone():
            raise CanvasRecoveryRefused('A recovery receipt already exists; inspect the current Posting run.')
        # Leave the route Canvas field empty: Posting consumes its original cached
        # operation result and builds its ordinary creation provenance on resume.
        cur.execute('''UPDATE meta_posting_submissions SET ad_results=%s::jsonb,
            status='FAILED', safe_error=%s, lease_token=NULL,lease_expires_at=NULL,updated_at=now()
            WHERE submission_id=%s::uuid RETURNING submission_id''',
                    (json.dumps(updated), 'Existing Instant Experience reconciled; resume this same saved two-ad run.', plan['submission_id']))
        if not cur.fetchone():
            raise CanvasRecoveryRefused('The saved Posting run disappeared; recovery was rolled back.')
    return dict(submission_id=plan['submission_id'], canvas_id=plan['canvas_id'],
                action='reconciled_existing_canvas', meta_writes=0, ready_to_resume=True)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission_id', type=UUID)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--expected-plan', default='')
    args = parser.parse_args()
    from supabase_backend import connect
    from meta_ads_client import MetaPostingClient
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SET TRANSACTION READ ONLY')
        cur.execute('SELECT * FROM meta_posting_submissions WHERE submission_id=%s', (args.submission_id,))
        row = dict(cur.fetchone() or {})
    plan = plan_recovery(row, MetaPostingClient())
    print(json.dumps(apply_recovery(connect, plan, expected_plan=args.expected_plan) if args.apply else plan, indent=2))


if __name__ == '__main__':
    main()
