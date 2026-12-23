-- The suppression table already indexes both recipient_hash and customer ID.
CREATE INDEX IF NOT EXISTS crm_dispatch_consent_idx
    ON crm_webhook_events (related_customer_id, received_at DESC)
    WHERE topic IN ('customers_email_marketing_consent/update','customers/delete','customers/redact');
CREATE INDEX IF NOT EXISTS crm_dispatch_frequency_idx
    ON crm_marketing_sends (recipient_hash, first_submitted_at DESC)
    WHERE NOT test_send AND status IN ('ACCEPTED','SUBMITTING','UNCERTAIN');
CREATE INDEX IF NOT EXISTS crm_dispatch_pending_idx
    ON crm_marketing_sends (campaign_id, due_at, recipient_hash)
    WHERE NOT test_send AND status='PENDING';
CREATE INDEX IF NOT EXISTS crm_dispatch_started_idx
    ON crm_marketing_sends (campaign_id)
    WHERE first_submitted_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS crm_dispatch_active_batch_idx
    ON crm_runtime_state ((value->>'campaign_send_id'))
    WHERE value->>'status' IN ('SUBMITTING','RETRY');
