"""Fill missing campaign delivery evidence. No recipient reads from OS or send operations."""
import logging
from uuid import UUID

from crm_logic import now
from crm_resend import Resend
from crm_webhooks import queue_resend_batch

LOG = logging.getLogger(__name__)
CHECKPOINT = 'campaign-delivery-lookup-v1'
LIMIT = 8

# Signed callbacks get the first ten minutes. Prefer new evidence to assumptions:
# a sent, opened or clicked status alone never becomes a delivery.
CANDIDATES = """
    SELECT s.id, s.provider_email_id
    FROM crm_campaigns c JOIN crm_marketing_sends s ON s.campaign_id=c.id
    WHERE c.status='SENT' AND c.sent_at BETWEEN now()-interval '48 hours' AND now()-interval '10 minutes'
      AND s.status='ACCEPTED' AND NOT s.test_send AND s.provider_email_id IS NOT NULL
      AND s.id > %s::uuid
      AND NOT EXISTS (SELECT 1 FROM crm_delivery_events e WHERE e.provider_id=s.provider_email_id
          AND e.event_type IN ('email.delivered','email.bounced','email.failed','email.suppressed','email.complained'))
    ORDER BY s.id LIMIT %s
"""


def check(store, provider, stop):
    # Never hold a database transaction or the dispatch worker's lease during API reads.
    state = store.state(CHECKPOINT) or {}
    rows = store.q(CANDIDATES, (state.get('after') or str(UUID(int=0)), LIMIT))
    if not rows and not state.get('after'):
        return 0
    batch = []
    for row in rows:
        if stop.is_set():
            return 0
        identity = str(UUID(str(row['provider_email_id'])))
        result = provider.request('GET', '/emails/' + identity) or {}
        if result.get('id') != identity or result.get('last_event') != 'delivered':
            continue
        # Retrieve Email exposes no event timestamp. The observation is explicitly
        # identified and timestamped at lookup. A late signed event can supply the
        # earlier actual timestamp. Reporting groups both by the same send ID.
        batch.append(dict(event_id='resend_lookup_delivered_' + identity, provider_id=identity,
                          event_type='email.delivered', occurred_at=now().isoformat(),
                          hard_bounce=False, clicked_url=None))
    count = queue_resend_batch(store, batch) if batch else 0
    store.set_state(CHECKPOINT, dict(after=str(rows[-1]['id']) if len(rows)==LIMIT else None,
                                     checked=len(rows), recovered=count, checked_at=now().isoformat()))
    return count


def run(store, stop):
    """Separate from dispatch so even a provider timeout cannot delay a campaign."""
    provider = Resend()
    if not provider.config.api_key:
        return
    while not stop.is_set():
        delay = 60
        try:
            # Defer to actual outbound work and shared provider rate limits.
            if not store.q("SELECT 1 FROM crm_campaigns WHERE status='SENDING' LIMIT 1", one=True):
                check(store, provider, stop)
                # Pause between full passes. A missing receipt should not cause
                # repeated per-minute reads of the same message for two days.
                if not store.state(CHECKPOINT).get('after'):
                    delay = 600
        except Exception as exc:
            LOG.warning('campaign_delivery_lookup_unavailable type=%s', type(exc).__name__)
            delay = 300
        stop.wait(delay)
