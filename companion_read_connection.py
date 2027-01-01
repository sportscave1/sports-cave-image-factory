"""Exclusive status transactions; never wrap job/control writes."""
from contextlib import contextmanager
from threading import Timer
from database_read_pool import display_connection

@contextmanager
def read_connection(factory):
    with display_connection(factory, transaction=True) as conn:
        # Existing factory has an 8s connect timeout. A client cancel also covers
        # pool-side query waits, which a server statement_timeout cannot cover.
        def cancel():
            try:
                if hasattr(conn, 'cancel'): conn.cancel()
            except Exception:
                pass
        watchdog = Timer(3, cancel)
        watchdog.daemon = True
        watchdog.start()
        try:
            with conn.cursor() as cur:
                cur.execute('SET LOCAL statement_timeout = 2500; SET LOCAL lock_timeout = 500')
            yield conn
        finally:
            watchdog.cancel()
            # A running cancellation must finish before another request leases
            # this socket. Otherwise it could interrupt an unrelated query.
            watchdog.join()
