"""Bounded, exclusive read connections; never caches account or order data."""
import atexit
import logging
import threading
from time import monotonic
from contextlib import contextmanager

_lock = threading.Lock()
_pools = {}


def _check_display_connection(conn):
    # A recently returned healthy socket needs no extra network round trip.
    # Never replay SQL, even if the transport dies during the next read.
    if monotonic() - getattr(conn, '_os_last_read', float('-inf')) >= 10:
        from psycopg_pool import ConnectionPool
        ConnectionPool.check_connection(conn)


def pool(database_url, *, statement_timeout_ms=8000, connect_timeout=8, display=False):
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    # Separate account validation's shorter deadline from Orders reads.
    key = (database_url, statement_timeout_ms, connect_timeout, display)
    with _lock:
        result = _pools.get(key)
        if result is None:
            result = ConnectionPool(
                database_url, min_size=1, max_size=3, timeout=connect_timeout,
                max_waiting=8, max_idle=60, max_lifetime=300, open=True,
                # These UI reads have no retry wrapper. Detect a dropped idle
                # socket before handing out a lease, never replay a statement.
                check=_check_display_connection if display else None,
                kwargs=dict(row_factory=dict_row, connect_timeout=connect_timeout,
                            prepare_threshold=None, autocommit=True,
                            options=(f'-c statement_timeout={statement_timeout_ms} '
                                     f'-c idle_in_transaction_session_timeout={statement_timeout_ms}')),
            )
            # Orders and account validation have their own cancellation
            # watchdogs and do not use the display pool or preflight.
            _pools[key] = result
        return result


@contextmanager
def connection(database_url, *, statement_timeout_ms=8000, connect_timeout=8):
    current = pool(database_url, statement_timeout_ms=statement_timeout_ms,
                   connect_timeout=connect_timeout)
    with current.connection(timeout=connect_timeout) as conn:
        yield conn


def close():
    with _lock:
        previous = list(_pools.values())
        _pools.clear()
    for current in previous:
        current.close()


def display_capable(factory):
    """Opt in only the OS factories that use the primary database."""
    factory.supports_display_pool = True
    return factory


@contextmanager
def display_connection(factory, *, transaction=False):
    """Exclusive lease for an explicitly selected display read, never a write.

    Keep slow UI queries separate from Orders and sign-in. Alternate database
    factories retain their own connection, transaction and row semantics.
    """
    if getattr(factory, 'supports_display_pool', False) is not True:
        with factory() as conn:
            yield conn
        return
    import supabase_backend as db
    current = pool(db._database_url_with_ssl(),
                   statement_timeout_ms=db._db_statement_timeout_ms(), display=True)
    with current.connection() as conn:
        if transaction:
            with conn.transaction():
                yield conn
        else:
            yield conn
        conn._os_last_read = monotonic()


def warm_application_reads():
    """Start transport setup in pool workers without blocking app startup.

    No account, order, certificate or edition records are read or cached.
    Normal authentication and migration readiness checks still run unchanged.
    """
    import os_accounts
    import supabase_backend as db
    try:
        if db.is_configured():
            pool(db._database_url_with_ssl(), statement_timeout_ms=db._db_statement_timeout_ms())
        if os_accounts.DEFAULT_STORE.is_configured():
            pool(os_accounts.DEFAULT_STORE._database_url(), statement_timeout_ms=4000, connect_timeout=4)
    except Exception as error:
        # Warming is optional; foreground reads retain their usual error path.
        logging.warning('Read transport warmup unavailable: %s', type(error).__name__)


def stats():
    """Credential-free process diagnostics for focused performance checks."""
    with _lock:
        return [current.get_stats() for current in _pools.values()]


atexit.register(close)
