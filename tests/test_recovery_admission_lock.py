"""Repair admission retries stay inside the initial database lock."""
from unittest.mock import Mock, patch
from uuid import uuid4
import pytest

import worker_health_queue as queue
from tests.test_worker_health_queue import operations, telemetry, continuous, store, database, pglite_database, failed, rows

ACTOR = 'auto-editions-repair'


class LockTimeout(Exception):
    sqlstate = '55P03'


def test_savepoint_releases_partial_locks_before_retry(operations):
    d, sql = operations
    pid = failed(d, sql, repair=True)
    key = str(uuid4())
    with d.connect() as conn, conn.cursor() as cur:
        real = cur.execute
        locks = []
        def contend(statement):
            if statement.startswith('LOCK TABLE'):
                locks.append(statement)
                if len(locks) < 3:
                    # Simulate an aborted transaction on disposable PostgreSQL.
                    try:
                        real('SELECT 1/0')
                    except Exception as exc:
                        raise LockTimeout() from exc
            real(statement)
        cursor = Mock()
        cursor.execute.side_effect = contend
        with patch.object(queue.time, 'sleep') as sleep:
            queue.admission_lock(cursor, ACTOR)
            assert sleep.call_count == 2
        assert len(locks) == 3 and len(set(locks)) == 1
        real('SELECT 1 AS healthy')
        assert cur.fetchone()['healthy'] == 1
    assert queue.submit(d.connect, pid, ACTOR, key, repair_confirmed=True)['accepted']
    assert queue.submit(d.connect, pid, ACTOR, key, repair_confirmed=True)['duplicate']
    assert len([row for row in rows(sql, 'auto_edition_onboarding_audit') if row['event']=='worker_health_queue_request']) == 1


@pytest.mark.parametrize('actor,error,expected,count', [
    (ACTOR, LockTimeout(), queue.RepairAdmissionBusy, 3),
    ('admin', LockTimeout(), LockTimeout, 1),
    (ACTOR, ConnectionError(), ConnectionError, 1),
    (ACTOR, TimeoutError(), TimeoutError, 1),
])
def test_only_known_prewrite_timeout_can_retry(actor, error, expected, count):
    statements = []
    def execute(statement):
        statements.append(statement)
        if statement.startswith('LOCK TABLE'):
            raise error
    cursor = Mock()
    cursor.execute.side_effect = execute
    with patch.object(queue.time, 'sleep'), pytest.raises(expected):
        queue.admission_lock(cursor, actor)
    assert len([s for s in statements if s.startswith('LOCK TABLE')]) == count
    assert all(s.startswith(('SAVEPOINT', 'ROLLBACK TO SAVEPOINT', 'RELEASE SAVEPOINT', 'LOCK TABLE')) for s in statements)
