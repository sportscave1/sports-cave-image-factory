"""Time a confirmed campaign with synthetic Shopify, provider pagination and pacing.

Run python -m tests.benchmark_crm_dispatch_pacing with CRM_TEST_POSTGRES=1
against tests/crm_postgres_server.mjs. The HTTP session is entirely simulated.
"""
import json
import os
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from crm_campaign_dispatcher import run_once
from crm_resend_batch import BatchTransport
from tests import test_crm_batch_dispatch as batch


class SimulatedSession:
    def __init__(self):
        self.keys = set()
        self.reads = 0
        self.posts = []
        self.sizes = []
        self.checks = set()

    def request(self, method, url, **kwargs):
        sleep(.075)
        if method == 'GET':
            self.reads += 1
            offset = int(kwargs.get('params',{}).get('after', 0))
            data = {'data': [], 'has_more': False}
            if '/contacts/' in url:
                from urllib.parse import unquote
                email=unquote(url.rsplit('/',1)[-1])
                self.checks.add(email)
                return SimpleNamespace(status_code=404, json=lambda: {'name':'not_found','message':'Contact not found'},
                    headers={'ratelimit-limit':'2','ratelimit-remaining':'1','ratelimit-reset':'1'})
            if url.endswith('/contacts'):
                data = {
                    'data': [{'email': f'fake{n}@example.test', 'id': str(n), 'unsubscribed': False}
                             for n in range(offset + 1, offset + 101)],
                    'has_more': offset < 2900,
                }
            else:
                assert url.endswith('/suppressions')
        else:
            assert method == 'POST' and url.endswith('/emails/batch')
            if not self.posts:
                assert {m['to'][0] for m in kwargs['json']} == self.checks
            self.sizes.append(len(kwargs['json']))
            self.posts.append(monotonic())
            key = kwargs['headers']['Idempotency-Key']
            assert key not in self.keys
            self.keys.add(key)
            data = {'data': [{'id': str(uuid.uuid4())} for _ in kwargs['json']]}
        return SimpleNamespace(status_code=200, json=lambda: data, headers={
            'ratelimit-limit': '2', 'ratelimit-remaining': '1', 'ratelimit-reset': '1'})


def run():
    if os.getenv('CRM_TEST_POSTGRES') != '1':
        raise RuntimeError('Requires the disposable loopback PostgreSQL fixture.')
    case = batch.DispatchTests()
    case.setUp()
    owner = str(uuid.uuid4())
    try:
        authority = batch.authority

        def synthetic_shop(rows):
            # Long dispatches must also pass the real 60-second recheck.
            case.engine.shop = authority(rows)
            return case.engine.shop

        with patch.object(batch, 'authority', synthetic_shop):
            campaign = case.queue(3000)
        case.engine.campaign_wake = Event()
        session = SimulatedSession()
        case.provider.batch_transport = BatchTransport(SimpleNamespace(session=session, config=case.config))
        start = monotonic()
        for _ in range(12):
            if not run_once(case.engine, owner):
                break
        else:
            raise AssertionError('Campaign did not drain.')
        duration = monotonic() - start
        rows = case.sends(campaign)
        accepted = {r['recipient_hash'] for r in rows if r['status'] == 'ACCEPTED'}
        assert len(rows) == len(accepted) == 3000
        assert session.sizes[0] == 8 and max(session.sizes) == 100
        assert len(session.keys) == len(session.posts) == 31
        assert session.posts[0]-start < 10
        print(json.dumps(dict(simulated_requests_per_second=2, provider_reads=session.reads,
                              unique_batches=len(session.keys), first_batch=session.sizes[0], accepted=len(accepted),
                              first_receipt_seconds=round(session.posts[0]-start, 2),
                              last_receipt_seconds=round(session.posts[-1]-start, 2),
                              elapsed_seconds=round(duration, 2))))
    finally:
        case.store.release(owner)
        case.tearDown()
        case.doCleanups()


if __name__ == '__main__':
    run()
