"""Durable PostgreSQL jobs shared by the OS and its existing worker."""
import uuid
from .common import AIError, SCOPE, dumps, identifier
from .store import Store

KINDS = {"assistant", "brief", "automation"}

class Jobs:
    def __init__(self, store=None):
        self.store = store or Store()

    def enqueue(self, owner, kind, payload, key, *, concurrency_key=None):
        if kind not in KINDS or not isinstance(payload, dict) or len(dumps(payload)) > 25000:
            raise ValueError("Invalid bounded job.")
        with self.store.db() as conn:
            self.store.lock(conn, 'enqueue:' + str(owner))
            existing = conn.execute('SELECT * FROM os_ai_private.jobs WHERE scope=%s AND owner_id=%s AND kind=%s AND dedup_key=%s',
                (SCOPE, str(owner), kind, str(owner) + ':' + key)).fetchone()
            if existing:
                return existing
            pending = conn.execute("SELECT count(*) AS n FROM os_ai_private.jobs WHERE scope=%s AND owner_id=%s AND status IN ('queued','running')", (SCOPE, str(owner))).fetchone()
            if pending['n'] >= 10:
                raise AIError('queue_full', 'This account already has 10 pending jobs. Wait or cancel a job before adding more.')
            return conn.execute("""INSERT INTO os_ai_private.jobs(scope,owner_id,kind,payload,dedup_key,concurrency_key,max_attempts)
                VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s) ON CONFLICT(scope,kind,dedup_key)
                DO UPDATE SET dedup_key=excluded.dedup_key RETURNING *""",
                (SCOPE, str(owner), kind, dumps(payload), str(owner) + ":" + key,
                 str(owner) + ":" + (concurrency_key or kind), 1 if kind == "assistant" else 3)).fetchone()

    def list(self, owner):
        with self.store.db() as conn:
            return conn.execute("""SELECT id,kind,status,attempts,cancel_requested,result,error_code,created_at,updated_at
                FROM os_ai_private.jobs WHERE scope=%s AND owner_id=%s ORDER BY created_at DESC LIMIT 50""", (SCOPE, str(owner))).fetchall()

    def cancel(self, owner, job_id):
        with self.store.db() as conn:
            result = conn.execute("""UPDATE os_ai_private.jobs SET cancel_requested=true,
                status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,updated_at=now()
                WHERE scope=%s AND owner_id=%s AND id=%s AND status IN ('queued','running') RETURNING id""",
                (SCOPE, str(owner), identifier(job_id))).fetchone()
            if not result:
                raise ValueError("No active job belongs to this account.")

    def claim(self):
        with self.store.db() as conn:
            self.store.lock(conn, "job-claim")
            # Expired assistant work may have consumed credits; never automatically repeat it.
            conn.execute("""UPDATE os_ai_private.jobs SET status=CASE
                WHEN cancel_requested THEN 'cancelled'
                WHEN kind='assistant' THEN 'paused'
                WHEN attempts>=max_attempts THEN 'failed' ELSE 'queued' END,
                error_code='lease_expired',lease_token=NULL,lease_until=NULL,updated_at=now()
                WHERE scope=%s AND status='running' AND lease_until<now()""", (SCOPE,))
            row = conn.execute("""SELECT j.* FROM os_ai_private.jobs j WHERE j.scope=%s AND j.status='queued'
                AND NOT j.cancel_requested AND j.available_at<=now()
                AND NOT EXISTS(SELECT 1 FROM os_ai_private.jobs active WHERE active.scope=j.scope
                    AND active.concurrency_key=j.concurrency_key AND active.status='running')
                ORDER BY j.created_at FOR UPDATE SKIP LOCKED LIMIT 1""", (SCOPE,)).fetchone()
            if not row:
                return None
            return conn.execute("""UPDATE os_ai_private.jobs SET status='running',attempts=attempts+1,
                lease_token=%s,lease_until=now()+interval '90 seconds',updated_at=now() WHERE id=%s RETURNING *""",
                (str(uuid.uuid4()), row["id"])).fetchone()

    def heartbeat(self, job):
        with self.store.db() as conn:
            row = conn.execute("""UPDATE os_ai_private.jobs SET lease_until=now()+interval '90 seconds',updated_at=now()
                WHERE scope=%s AND id=%s AND lease_token=%s AND status='running' AND lease_until>now()
                RETURNING cancel_requested""", (SCOPE, job["id"], job["lease_token"])).fetchone()
            return row is not None and not row["cancel_requested"]

    def finish(self, job, result=None, error=None):
        code = error.code if isinstance(error, AIError) else "permission_denied" if isinstance(error, PermissionError) else "job_failed"
        retry = isinstance(error, AIError) and error.retryable and job["attempts"] < job["max_attempts"] and job["kind"] != "assistant"
        status = "queued" if retry else "cancelled" if code == "cancelled" else "failed" if error else "completed"
        with self.store.db() as conn:
            conn.execute("""UPDATE os_ai_private.jobs SET status=%s,result=%s::jsonb,error_code=%s,
                lease_token=NULL,lease_until=NULL,available_at=now()+interval '1 minute',updated_at=now()
                WHERE scope=%s AND id=%s AND lease_token=%s AND status='running'""",
                (status, dumps(result or {}), code if error else "", SCOPE, job["id"], job["lease_token"]))
