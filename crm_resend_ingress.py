"""Coalesce signed Resend bursts. Acknowledge only committed receipts, never RAM."""
import asyncio
from collections import deque
from time import monotonic
from weakref import WeakKeyDictionary

from starlette.concurrency import run_in_threadpool

from crm_callback_store import Connection
from crm_resend_event_worker import log
from crm_store import Store

# Leave one connection in the four-slot callback pool for reconciliation.
WRITERS = 3
BATCH_SIZE = 100
CAPACITY = 1200
WINDOW = .035
TIMEOUT = 4
_inboxes = WeakKeyDictionary()


class Inbox:
    """One event loop owns all state. Cancellation cannot cancel another caller's write."""
    def __init__(self):
        self.pending = deque()
        self.writers = set()
        self.outstanding = 0

    async def submit(self, event):
        if self.outstanding >= CAPACITY:
            log('backpressure')
            return False
        result = asyncio.get_running_loop().create_future()
        self.pending.append((event, result))
        self.outstanding += 1
        self.schedule()
        try:
            return await asyncio.wait_for(result, TIMEOUT)
        except asyncio.TimeoutError:
            log('commit_timeout')
            return False

    def schedule(self):
        needed = min(WRITERS, (len(self.pending) + BATCH_SIZE - 1) // BATCH_SIZE)
        while len(self.writers) < needed:
            task = asyncio.create_task(self.flush())
            self.writers.add(task)
            task.add_done_callback(self.finished)

    def finished(self, task):
        self.writers.discard(task)
        self.schedule()

    async def flush(self):
        from crm_webhooks import queue_resend_batch
        await asyncio.sleep(WINDOW)
        batch = [self.pending.popleft() for _ in range(min(BATCH_SIZE, len(self.pending)))]
        if not batch:
            return
        committed = False
        started = monotonic()
        try:
            inserted = await run_in_threadpool(queue_resend_batch, Store(Connection), [e for e, _ in batch])
            committed = True
            log('batch_committed', received=len(batch), inserted=inserted,
                duration_ms=round((monotonic()-started)*1000, 1))
        except Exception as exc:
            log('processing_failed', error_type=type(exc).__name__, count=len(batch))
        finally:
            self.outstanding -= len(batch)
            for _, result in batch:
                if not result.done():
                    result.set_result(committed)


async def submit(event):
    loop = asyncio.get_running_loop()
    if loop not in _inboxes:
        _inboxes[loop] = Inbox()
    return await _inboxes[loop].submit(event)
