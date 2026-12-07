"""Optional thread in sports_cave_worker. Never starts during import."""
import logging
import os
import threading
from .common import AIError, enabled, now
from .store import Store
from .jobs import Jobs
from .security import Access
from .assistant import Assistant
from .brief import Briefs
from .automation import Automations

LOG = logging.getLogger(__name__)

def worker_enabled():
    return enabled() and os.getenv("SPORTS_CAVE_AI_WORKER_ENABLED", "").lower() in {"1", "true"}

def process(job, store, stop):
    jobs, access = Jobs(store), Access()
    cancelled = threading.Event()
    finished = threading.Event()
    def heartbeat():
        while not finished.wait(15):
            try:
                if stop.is_set() or not worker_enabled() or not jobs.heartbeat(job):
                    cancelled.set()
            except AIError:
                cancelled.set()
    thread = threading.Thread(target=heartbeat, name="ai-job-lease", daemon=True)
    thread.start()
    def is_cancelled():
        return cancelled.is_set() or stop.is_set() or not worker_enabled()
    try:
        if not jobs.heartbeat(job):
            raise AIError("cancelled", "The job was cancelled.")
        owner, payload = job["owner_id"], job["payload"]
        access.user(owner)
        if job["kind"] == "assistant":
            access.require(owner, "AI Assistant")
            answer = Assistant(store, access).answer(owner, payload["conversation_id"], payload["question"],
                payload["sources"], payload["dates"], cancelled=is_cancelled, request_id=str(job["id"]))
            result = {"conversation_id": payload["conversation_id"], "answered": bool(answer)}
        elif job["kind"] == "brief":
            report = Briefs(store, access).generate(owner, payload.get("date"), key="job:" + str(job["id"]),
                cancelled=is_cancelled, previous_report_id=payload.get("previous_report_id"))
            result = {"report_id": str(report["id"]), "commentary_status": report["body"]["commentary_status"]}
        else:
            result = Automations(store, access).run(owner, payload, job_id=str(job["id"]), cancelled=is_cancelled,
                                                   force_dry=payload.get("force_dry") is True)
        jobs.finish(job, result=result)
    except Exception as exc:
        jobs.finish(job, error=exc)
        LOG.warning("os_ai_job_failed job=%s type=%s", job["id"], type(exc).__name__)
    finally:
        finished.set()
        thread.join(timeout=2)

def run(stop):
    store, last_schedule, scheduler_error = Store(), 0, ''
    import time
    while not stop.is_set():
        if not worker_enabled():
            stop.wait(10)
            continue
        try:
            with store.db() as conn:
                store.upsert(conn, "worker", "system", {"last_seen": now().isoformat(),
                    "scheduler_error": scheduler_error}, key="heartbeat")
            if time.monotonic() - last_schedule >= 30:
                try:
                    Automations(store).schedule()
                    scheduler_error = ''
                except Exception as exc:
                    scheduler_error = exc.code if isinstance(exc, AIError) else type(exc).__name__
                    LOG.warning('os_ai_scheduler_unavailable type=%s', type(exc).__name__)
                last_schedule = time.monotonic()
            job = Jobs(store).claim()
            if job:
                process(job, store, stop)
                continue
        except Exception as exc:
            LOG.warning("os_ai_worker_unavailable type=%s", type(exc).__name__)
        stop.wait(5)
