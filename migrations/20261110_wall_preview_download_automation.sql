ALTER TABLE public.wall_preview_email_jobs
    DROP CONSTRAINT IF EXISTS wall_preview_email_jobs_kind_check;
ALTER TABLE public.wall_preview_email_jobs
    ADD CONSTRAINT wall_preview_email_jobs_kind_check
    CHECK (kind IN ('requested','4h','24h','48h','7d'));

UPDATE public.wall_preview_email_jobs
SET state='suppressed', reason='legacy_flow_retired', finished_at=now()
WHERE state='queued' AND kind IN ('4h','24h')
AND EXISTS (SELECT 1 FROM public.wall_previews p WHERE p.id=preview_id
            AND COALESCE(p.attribution->>'capture_mode','') <> 'download');

CREATE INDEX IF NOT EXISTS idx_wall_previews_download_purchase_email
    ON public.wall_previews (product_id,customer_email)
    WHERE attribution->>'capture_mode'='download' AND purchased_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_wall_previews_download_purchase_customer
    ON public.wall_previews (product_id,shopify_customer_id)
    WHERE attribution->>'capture_mode'='download' AND purchased_at IS NULL;
