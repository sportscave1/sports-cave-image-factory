"""Campaign worker checkpoints and bounded recovery, separate from batch receipts."""
import json
import logging
import uuid
from datetime import timedelta

from crm_navigation import require

LOG = logging.getLogger(__name__)
MAX_FAILURES = 5
CHECKPOINT = 'campaign-dispatch-completed'
FAULT = 'campaign-dispatch-fault:'


def checkpoint(engine, worked, elapsed):
    """Only after a leased pass including schedule checks and completion commits."""
    at = engine.clock()
    previous = getattr(engine, '_last_campaign_checkpoint', None)
    if not worked and previous and at - previous < timedelta(seconds=30):
        return
    engine.store.set_state(CHECKPOINT, dict(completed=at.isoformat(), enabled=bool(engine.config.enabled),
                                             duration_ms=round(elapsed * 1000), dispatched=bool(worked)))
    engine._last_campaign_checkpoint = at
    log = LOG.warning if elapsed >= 120 else LOG.info
    log('campaign_dispatch_completed enabled=%s dispatched=%s elapsed_ms=%d',
        engine.config.enabled, worked, round(elapsed * 1000))


def defer(engine, campaign, error):
    """A failing upstream read must not monopolise the next due campaign slot."""
    from crm_resend_batch import BatchError
    engine.hold_lease()
    previous = campaign.get('dispatch_fault') or {}
    attempts = min(MAX_FAILURES, int(previous.get('attempts', 0)) + 1)
    cooldown = 10 * 2 ** (attempts - 1)
    reason = 'verification' if isinstance(error, (ValueError, TimeoutError)) else 'worker'
    if isinstance(error, BatchError):
        reason = 'provider'
        cooldown = max(cooldown, min(error.retry_after, 86400))
    state = dict(attempts=attempts, reason=reason, token=str(uuid.uuid4()),
                 retry_at=(engine.clock() + timedelta(seconds=cooldown)).isoformat(),
                 paused=attempts >= MAX_FAILURES)
    engine.store.q("""INSERT INTO crm_runtime_state(key,value)
        SELECT %s,%s::jsonb FROM crm_campaigns WHERE id=%s AND status='SENDING' AND campaign_send_id=%s
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()
        WHERE crm_runtime_state.value->>'token'=%s""",
        (FAULT+str(campaign['campaign_send_id']), json.dumps(state), campaign['id'],
         campaign['campaign_send_id'], previous.get('token')))
    LOG.warning('campaign_dispatch_deferred campaign_id=%s reason=%s attempts=%s paused=%s',
                campaign['id'], reason, attempts, state['paused'])


def retry_checks(store, user, identity, send_id, token):
    """Clear only the observed exhausted check. Never reset recipients, keys or batch backoff."""
    require(user, 'crm_campaigns_manage')
    with store.db() as conn:
        active = conn.execute("""SELECT 1 FROM crm_campaigns
            WHERE id=%s AND campaign_send_id=%s AND status='SENDING'
              AND audience_snapshot_id IS NOT NULL FOR UPDATE""", (identity, send_id)).fetchone()
        if not active:
            return False
        return bool(conn.execute("""DELETE FROM crm_runtime_state
            WHERE key=%s AND value->>'paused'='true' AND value->>'token'=%s
              AND (value->>'retry_at')::timestamptz<=now()
              AND EXISTS (SELECT 1 FROM crm_marketing_sends WHERE campaign_id=%s
                  AND NOT test_send AND status IN ('PENDING','SUBMITTING'))
              AND NOT EXISTS (SELECT 1 FROM crm_marketing_sends WHERE campaign_id=%s
                  AND NOT test_send AND status='UNCERTAIN') RETURNING key""",
            (FAULT+str(send_id), token, identity, identity)).fetchone())
