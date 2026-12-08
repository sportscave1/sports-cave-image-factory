"""Explicit test-only loopback SQL adapter; serialises transactions for PGlite."""
import json
import os
import threading
import urllib.request
import urllib.error

LOCK = threading.RLock()

class Cursor:
    def __init__(self, data):
        self.rows, self.description = data['rows'], data.get('fields')
    def fetchone(self):
        return self.rows[0] if self.rows else None
    def fetchall(self):
        return self.rows

class Connection:
    def __enter__(self):
        LOCK.acquire()
        try:
            self.execute('BEGIN')
            return self
        except BaseException:
            LOCK.release()
            raise
    def __exit__(self, exc, *_):
        try:
            self.execute('ROLLBACK' if exc else 'COMMIT')
        finally:
            LOCK.release()
    def execute(self, sql, args=()):
        chunks = sql.split('%s')
        sql = chunks[0] + ''.join('$'+str(i)+part for i,part in enumerate(chunks[1:],1))
        port = int(os.environ['AI_FIXTURE_SQL_PORT'])
        req = urllib.request.Request(f'http://127.0.0.1:{port}',data=json.dumps({'sql':sql,'args':args},default=str).encode(),
            headers={'Content-Type':'application/json','X-Fixture-Token':os.environ['AI_FIXTURE_TOKEN']})
        try:
            with urllib.request.urlopen(req,timeout=20) as response:
                return Cursor(json.load(response))
        except urllib.error.HTTPError as exc:
            with exc:
                message=json.load(exc)['error']
            raise RuntimeError(message) from None

def connect():
    return Connection()
