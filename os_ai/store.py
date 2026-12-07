"""Server-only PostgreSQL persistence. No implicit migration or local fallback."""
from contextlib import contextmanager
import copy
import uuid
from .common import AIError, DEFAULT_CONFIG, SCOPE, dumps, identifier, validate_config

class Store:
    def __init__(self, connect=None):
        self._connect = connect

    def connect(self):
        if self._connect:
            return self._connect()
        # Reuse the app's server connection, never its public Data API.
        from supabase_backend import connect
        return connect()

    @contextmanager
    def db(self):
        try:
            with self.connect() as conn:
                conn.execute("SET LOCAL statement_timeout='8000ms'")
                conn.execute("SET LOCAL lock_timeout='3000ms'")
                yield conn
        except (AIError, ValueError, PermissionError):
            raise
        except Exception:
            raise AIError("storage_unavailable", "AI storage is unavailable. Check the reviewed AI migration and database connection. No success is confirmed.") from None

    def config(self, conn=None):
        if conn is None:
            with self.db() as conn:
                return self.config(conn)
        row = conn.execute("SELECT body FROM os_ai_private.records WHERE scope=%s AND kind='config' AND dedup_key='global'",
                           (SCOPE,)).fetchone()
        return copy.deepcopy(row["body"] if row else DEFAULT_CONFIG)

    def save_config(self, config, owner):
        validate_config(config)
        with self.db() as conn:
            self.lock(conn, "usage")
            row = self.upsert(conn, "config", owner, config, key="global")
            self.insert(conn, "audit", owner, {"event": "ai_config_changed", "config": config})
            return row

    @staticmethod
    def lock(conn, key):
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ("os-ai:" + key,))

    def insert(self, conn, kind, owner, body, *, key=None, record_id=None):
        row = conn.execute("""INSERT INTO os_ai_private.records(id,scope,kind,owner_id,dedup_key,body)
            VALUES(%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT(scope,kind,dedup_key)
            DO UPDATE SET dedup_key=excluded.dedup_key RETURNING *""",
            (record_id or str(uuid.uuid4()), SCOPE, kind, str(owner), key, dumps(body))).fetchone()
        if str(row['owner_id']) != str(owner):
            raise PermissionError('This duplicate key is unavailable to this account.')
        return row

    def upsert(self, conn, kind, owner, body, *, key):
        return conn.execute("""INSERT INTO os_ai_private.records(scope,kind,owner_id,dedup_key,body)
            VALUES(%s,%s,%s,%s,%s::jsonb) ON CONFLICT(scope,kind,dedup_key)
            DO UPDATE SET body=excluded.body,version=os_ai_private.records.version+1,updated_at=now()
            RETURNING *""", (SCOPE, kind, str(owner), key, dumps(body))).fetchone()

    def create(self, kind, owner, body, *, key=None, record_id=None):
        with self.db() as conn:
            return self.insert(conn, kind, owner, body, key=key, record_id=record_id)

    def get(self, kind, record_id, owner, *, conn=None, for_update=False):
        identifier(record_id)
        if conn is None:
            with self.db() as conn:
                return self.get(kind, record_id, owner, conn=conn, for_update=for_update)
        row = conn.execute("SELECT * FROM os_ai_private.records WHERE scope=%s AND kind=%s AND id=%s AND owner_id=%s" +
                           (" FOR UPDATE" if for_update else ""), (SCOPE, kind, record_id, str(owner))).fetchone()
        if not row:
            raise PermissionError("Record is unavailable to this account.")
        return row

    def list(self, kind, owner, *, limit=50, offset=0):
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 10000:
            raise ValueError("Invalid pagination.")
        with self.db() as conn:
            return conn.execute("""SELECT * FROM os_ai_private.records WHERE scope=%s AND kind=%s AND owner_id=%s
                ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""", (SCOPE, kind, str(owner), limit, offset)).fetchall()

    def update(self, conn, row, body):
        result = conn.execute("""UPDATE os_ai_private.records SET body=%s::jsonb,version=version+1,updated_at=now()
            WHERE scope=%s AND id=%s AND owner_id=%s AND version=%s RETURNING *""",
            (dumps(body), SCOPE, row["id"], row["owner_id"], row["version"])).fetchone()
        if not result:
            raise AIError("conflict", "This record changed. Reload it before continuing.")
        return result

    def reserve(self, feature, model, owner):
        with self.db() as conn:
            self.lock(conn, "usage")
            config = self.config(conn)
            if not config["enabled"] or not config["features"].get(feature):
                raise AIError("disabled", "AI is disabled for this feature. Ordinary OS functions remain available.")
            if not config["model"] or model != config["model"]:
                raise AIError("model_unavailable", "Choose the configured model in Developer → AI.")
            amount = config["max_input_tokens"] + config["max_output_tokens"]
            usage = conn.execute("""SELECT COALESCE(SUM(charged_tokens),0) AS charged,
                COUNT(*) FILTER(WHERE created_at > now()-interval '1 minute') AS recent,
                COUNT(*) FILTER(WHERE status='reserved' AND lease_until>now()) AS active
                FROM os_ai_private.usage WHERE scope=%s AND
                (created_at>now()-interval '24 hours' OR (status='reserved' AND lease_until>now()))""", (SCOPE,)).fetchone()
            if int(usage["charged"]) + amount > config["daily_token_limit"]:
                raise AIError("usage_ceiling", "The application's rolling 24-hour token ceiling has been reached. This is not the OpenAI credit balance.")
            if usage["active"] >= config["concurrency"] or usage["recent"] >= config["requests_per_minute"]:
                raise AIError("busy", "AI request capacity is busy. Wait a minute and retry.", True)
            row = conn.execute("""INSERT INTO os_ai_private.usage(scope,feature,model,owner_id,charged_tokens,lease_until)
                VALUES(%s,%s,%s,%s,%s,now()+interval '3 minutes') RETURNING *""",
                (SCOPE, feature, model, str(owner), amount)).fetchone()
            return row, config

    def settle(self, reservation, *, status, input_tokens=None, output_tokens=None, code="", request_id=""):
        # Unknown outcomes retain the full reservation. Never make an uncertain call free.
        known = type(input_tokens) is int and type(output_tokens) is int and min(input_tokens, output_tokens) >= 0
        charged = input_tokens + output_tokens if known else reservation["charged_tokens"]
        with self.db() as conn:
            conn.execute("""UPDATE os_ai_private.usage SET status=%s,input_tokens=%s,output_tokens=%s,
                charged_tokens=%s,error_code=%s,request_id=%s,finished_at=now()
                WHERE id=%s AND scope=%s AND status='reserved'""",
                (status, input_tokens if known else None, output_tokens if known else None, charged,
                 code[:80], request_id[:120], reservation["id"], SCOPE))

    def usage(self):
        with self.db() as conn:
            return conn.execute("""SELECT feature,model,COUNT(*) AS requests,SUM(charged_tokens) AS accounted_tokens,
                SUM(input_tokens) AS input_tokens,SUM(output_tokens) AS output_tokens,
                COUNT(*) FILTER(WHERE input_tokens IS NULL) AS unknown_or_reserved
                FROM os_ai_private.usage WHERE scope=%s AND created_at>now()-interval '24 hours'
                GROUP BY feature,model ORDER BY feature,model""", (SCOPE,)).fetchall()

    def usage_history(self):
        with self.db() as conn:
            return conn.execute("""SELECT feature,model,status,error_code,request_id,input_tokens,output_tokens,created_at
                FROM os_ai_private.usage WHERE scope=%s ORDER BY created_at DESC LIMIT 50""", (SCOPE,)).fetchall()

    def connection_state(self):
        with self.db() as conn:
            row = conn.execute("SELECT body FROM os_ai_private.records WHERE scope=%s AND kind='connection_status' AND dedup_key='global'", (SCOPE,)).fetchone()
            return row['body'] if row else {}

    def save_connection_state(self, owner, state):
        with self.db() as conn:
            self.upsert(conn, 'connection_status', owner, state, key='global')

    def worker_state(self):
        with self.db() as conn:
            row = conn.execute("SELECT body FROM os_ai_private.records WHERE scope=%s AND kind='worker' AND dedup_key='heartbeat'", (SCOPE,)).fetchone()
            return row['body'] if row else {}
