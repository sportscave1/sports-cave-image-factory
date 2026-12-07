-- Additive server-only AI control plane. No provider writes or enabled schedules.
BEGIN;
CREATE SCHEMA IF NOT EXISTS os_ai_private;
REVOKE ALL ON SCHEMA os_ai_private FROM PUBLIC, anon, authenticated;
CREATE TABLE IF NOT EXISTS os_ai_private.records (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), scope text NOT NULL,
 kind text NOT NULL, owner_id text NOT NULL, dedup_key text,
 body jsonb NOT NULL, version integer NOT NULL DEFAULT 1,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(scope,kind,dedup_key), CHECK(jsonb_typeof(body)='object')
);
CREATE INDEX IF NOT EXISTS ai_records_owner ON os_ai_private.records(scope,kind,owner_id,created_at DESC,id DESC);
CREATE TABLE IF NOT EXISTS os_ai_private.usage (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), scope text NOT NULL,
 owner_id text NOT NULL, feature text NOT NULL, model text NOT NULL,
 status text NOT NULL DEFAULT 'reserved', charged_tokens bigint NOT NULL CHECK(charged_tokens>=0),
 input_tokens bigint, output_tokens bigint, error_code text NOT NULL DEFAULT '',
 request_id text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now(),
 lease_until timestamptz NOT NULL, finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS ai_usage_window ON os_ai_private.usage(scope,created_at DESC);
CREATE TABLE IF NOT EXISTS os_ai_private.jobs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), scope text NOT NULL, owner_id text NOT NULL,
 kind text NOT NULL, dedup_key text NOT NULL, concurrency_key text NOT NULL, payload jsonb NOT NULL,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','failed','cancelled','paused')),
 attempts integer NOT NULL DEFAULT 0, max_attempts integer NOT NULL DEFAULT 3 CHECK(max_attempts BETWEEN 1 AND 3),
 lease_token uuid, lease_until timestamptz, available_at timestamptz NOT NULL DEFAULT now(),
 cancel_requested boolean NOT NULL DEFAULT false, result jsonb NOT NULL DEFAULT '{}',
 error_code text NOT NULL DEFAULT '', created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE(scope,kind,dedup_key)
);
CREATE INDEX IF NOT EXISTS ai_jobs_due ON os_ai_private.jobs(scope,status,available_at,created_at);
CREATE INDEX IF NOT EXISTS ai_jobs_owner ON os_ai_private.jobs(scope,owner_id,created_at DESC);
ALTER TABLE os_ai_private.records ENABLE ROW LEVEL SECURITY;
ALTER TABLE os_ai_private.usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE os_ai_private.jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA os_ai_private FROM PUBLIC, anon, authenticated;
-- OS authentication is enforced on the trusted server; no Data API policies.
COMMIT;
