"""Supervise the operational CRM worker in the existing Render worker service."""

import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from worker_memory import MemoryMonitor

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger(__name__)
# Direct Google reporting is on demand. The retired import/repair child only
# polled no-op entry points; CRM and its independent delivery threads stay intact.
WORKERS = {
    "crm": ("crm_worker.py",),
    "product-onboarding": ("shopify_product_onboarding.py",),
}
RESTART_SECONDS = 5
SHUTDOWN_SECONDS = 20


class Supervisor:
    def __init__(self):
        self.stop = threading.Event()
        self.children = {}
        self.restart_at = {}
        self.memory = MemoryMonitor()

    def request_stop(self, *_args):
        self.stop.set()

    def check_children(self):
        workers = ({**WORKERS, "daily-briefs": ("daily_brief_worker.py",)}
                   if os.getenv("SPORTS_CAVE_HOSTED_BRIEFS", "").strip() == "1" else WORKERS)
        for name, args in workers.items():
            if self.stop.is_set():
                break
            child = self.children.get(name)
            if child is not None:
                code = child.poll()
                if code is None:
                    continue
                LOG.warning("worker_exited worker=%s exit_code=%s restart_seconds=%s",
                            name, code, RESTART_SECONDS)
                del self.children[name]
                self.restart_at[name] = time.monotonic() + RESTART_SECONDS
            if time.monotonic() < self.restart_at.get(name, 0):
                continue
            try:
                # No env override: children inherit the service's complete
                # environment. Streams remain attached to Render's log capture.
                child = subprocess.Popen([sys.executable, "-u", *args], cwd=ROOT)
            except OSError as exc:
                # Never print exception text, commands, or environment values.
                LOG.error("worker_start_failed worker=%s error_type=%s restart_seconds=%s",
                          name, type(exc).__name__, RESTART_SECONDS)
                self.restart_at[name] = time.monotonic() + RESTART_SECONDS
            else:
                self.children[name] = child
                LOG.info("worker_started worker=%s pid=%s", name, child.pid)

    def shutdown(self):
        self.stop.set()
        deadline = time.monotonic() + SHUTDOWN_SECONDS
        # Signal all children before waiting on either one.
        for name, child in self.children.items():
            if child.poll() is None:
                LOG.info("worker_stopping worker=%s", name)
                try:
                    child.terminate()
                except ProcessLookupError:
                    pass
        for name, child in self.children.items():
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                LOG.warning("worker_shutdown_timeout worker=%s", name)
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                child.wait()
        self.children.clear()

    def run(self):
        from os_ai.worker import worker_enabled, run as ai_run
        ai_thread = None
        if worker_enabled():
            ai_thread = threading.Thread(target=ai_run, args=(self.stop,), name='os-ai-automation', daemon=True)
            ai_thread.start()
        from product_quiz_worker import enabled as quiz_enabled, run as quiz_run
        quiz_thread = None
        if quiz_enabled():
            quiz_thread = threading.Thread(target=quiz_run,args=(self.stop,),name='product-quiz-reconciliation',daemon=True)
            quiz_thread.start()
        from auto_editions_discovery import enabled, run as discovery_run
        discovery_thread = None
        if enabled():
            discovery_thread = threading.Thread(target=discovery_run,args=(self.stop,),
                                                name='auto-editions-discovery',daemon=True)
            discovery_thread.start()
        try:
            while not self.stop.is_set():
                self.check_children()
                self.memory.sample(self.children)
                self.stop.wait(0.5)
        finally:
            self.shutdown()
            if ai_thread:
                ai_thread.join(timeout=SHUTDOWN_SECONDS)
            if discovery_thread:
                discovery_thread.join(timeout=SHUTDOWN_SECONDS)
            if quiz_thread:
                quiz_thread.join(timeout=SHUTDOWN_SECONDS)
        return 0


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    supervisor = Supervisor()
    previous = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, supervisor.request_stop)
        return supervisor.run()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
