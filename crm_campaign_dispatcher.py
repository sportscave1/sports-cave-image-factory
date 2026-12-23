"""Dedicated dispatch lane for durably verified native campaigns.

The wake-up is a hint. Startup and periodic polling recover lost notifications
and expired owners using the same campaign receipts and provider keys.
"""
import logging
from time import monotonic

from crm_campaign_dispatch import dispatch
from crm_campaign_schedule import activate_due
from crm_engine import Engine, WorkerStopping
from crm_store import Store

LOG = logging.getLogger(__name__)


def run_once(engine, owner):
    if not engine.store.lease(owner):
        return False
    started = monotonic()
    engine.owner = owner
    try:
        engine.hold_lease()
        if engine.config.enabled:
            activate_due(engine.store)
        worked = dispatch(engine)
        engine.hold_lease()
        engine.complete_campaigns()
        from crm_campaign_watch import checkpoint
        checkpoint(engine, worked, monotonic() - started)
        return worked
    finally:
        engine.owner = None


def run(store, shop, stop, wake, owner):
    # The automation thread and this thread share a process lease so a legacy
    # worker cannot dispatch concurrently during a rolling deploy. They never
    # share a database connection, Shopify session, transport or run loop.
    connection = None
    if store.connect is None:
        from crm_publication_connection import Connection
        from supabase_backend import connect
        connection = Connection(connect)
    engine = Engine(Store(connection or store.connect), shop)
    engine.stop_requested = stop.is_set
    engine.campaign_wake = wake
    failures = 0
    try:
        while not stop.is_set():
            wake.clear()
            try:
                started = monotonic()
                worked = run_once(engine, owner)
            except WorkerStopping:
                break
            except Exception as exc:
                failures = min(failures + 1, 5)
                LOG.warning('campaign_dispatch_retry type=%s attempt=%s', type(exc).__name__, failures)
                stop.wait(min(30, 2**failures))
                continue
            failures = 0
            if worked:
                LOG.info('campaign_dispatch_pass elapsed_ms=%d', round(1000*(monotonic()-started)))
            elif not stop.is_set():
                wake.wait(1)
    finally:
        if connection:
            connection.close()
