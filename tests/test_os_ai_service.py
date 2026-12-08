"""Offline provider contracts: no app/server imports or inherited credentials."""
import copy
import os
import threading
import unittest
from unittest.mock import patch
import httpx
from os_ai.common import AIError, DEFAULT_CONFIG
from os_ai.service import Service


class Meter:
    def __init__(self):
        self.value = copy.deepcopy(DEFAULT_CONFIG)
        self.value.update(enabled=True, model='fixture-model', daily_token_limit=50000)
        self.value['features'] = dict.fromkeys(self.value['features'], True)
        self.rows = []
        self.lock = threading.Lock()
        self.connection = {}

    def save_connection_state(self, owner, state):
        self.connection = state

    def connection_state(self):
        return self.connection

    def worker_state(self):
        return {}

    def config(self):
        return copy.deepcopy(self.value)

    def reserve(self, feature, model, owner):
        with self.lock:
            amount = self.value['max_input_tokens'] + self.value['max_output_tokens']
            if sum(r['charged_tokens'] for r in self.rows) + amount > self.value['daily_token_limit']:
                raise AIError('usage_ceiling', 'Ceiling reached.')
            row = {'id': len(self.rows), 'charged_tokens': amount, 'feature': feature, 'model': model}
            self.rows.append(row)
            return row, self.config()

    def settle(self, reservation, **values):
        reservation.update(values)
        if values.get('input_tokens') is not None:
            reservation['charged_tokens'] = values['input_tokens'] + values['output_tokens']


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'SPORTS_CAVE_AI_ENABLED': '1', 'OPENAI_API_KEY': 'fixture',
            'OPENAI_ORG_ID': 'org-fixture', 'OPENAI_PROJECT_ID': 'proj-fixture'}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.meter = Meter()
        self.requests = []

    def service(self, response=None):
        def handler(request):
            self.requests.append(request)
            if request.url.path.endswith('/input_tokens'):
                return httpx.Response(200, json={'input_tokens': 14})
            if response:
                return response(request)
            return httpx.Response(200, json={'status': 'completed', 'model': 'fixture-model',
                'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'OK'}]}],
                'usage': {'input_tokens': 14, 'output_tokens': 2}})
        client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return Service(self.meter, client, sleep=lambda _: None)

    def test_real_request_contract_uses_project_and_settles(self):
        import json
        result = self.service().test('user')
        self.assertTrue(result['ok'])
        request = self.requests[-1]
        body = json.loads(request.content)
        self.assertFalse(body['store'])
        self.assertEqual(request.headers['OpenAI-Project'], 'proj-fixture')
        self.assertEqual(request.headers['OpenAI-Organization'], 'org-fixture')
        self.assertEqual(self.meter.rows[0]['charged_tokens'], 16)

    def test_missing_credentials_never_calls_transport(self):
        os.environ.pop('OPENAI_API_KEY')
        with self.assertRaisesRegex(AIError, 'server secrets'):
            self.service().test('user')
        self.assertEqual(self.requests, [])

    def test_forbidden_model_is_not_misreported_as_bad_credentials(self):
        def failure(_):
            return httpx.Response(403,json={'error':{'code':'model_not_found','message':'private provider detail'}})
        with self.assertRaises(AIError) as raised:
            self.service(failure).test('user')
        self.assertEqual(raised.exception.code,'model_unavailable')
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.meter.rows[0]['charged_tokens'],0)
        self.assertEqual(self.meter.connection['error_code'],'model_unavailable')
        self.assertNotIn('private provider detail',str(raised.exception))

    def test_kill_switch_never_calls_transport(self):
        os.environ['SPORTS_CAVE_AI_ENABLED'] = '0'
        with self.assertRaises(AIError):
            self.service().test('user')
        self.assertFalse(self.requests)

    def test_disabled_default_and_missing_model_are_safe_fallbacks(self):
        self.meter.value = copy.deepcopy(DEFAULT_CONFIG)
        with self.assertRaises(AIError) as disabled:
            self.service().generate('brief', 'Summarise', {}, owner='user')
        self.assertEqual(disabled.exception.code, 'disabled')
        self.meter.value['enabled'] = True
        self.meter.value['features']['brief'] = True
        with self.assertRaises(AIError) as missing:
            self.service().generate('brief', 'Summarise', {}, owner='user')
        self.assertEqual(missing.exception.code, 'model_unavailable')
        self.assertFalse(self.requests)
        self.assertFalse(self.meter.rows)

    def test_quota_is_not_retried_and_raw_error_is_not_exposed(self):
        def failure(_):
            return httpx.Response(429, json={'error': {'code': 'credit_balance_exhausted', 'message': 'sensitive'}})
        with self.assertRaises(AIError) as raised:
            self.service(failure).test('user')
        self.assertEqual(raised.exception.code, 'credits_exhausted')
        self.assertNotIn('sensitive', str(raised.exception))
        self.assertEqual(len(self.requests), 2)

    def test_temporary_rate_limit_retries_once(self):
        def failure(_):
            return httpx.Response(429, headers={'retry-after': '1'}, json={'error': {'code': 'rate_limit_error'}})
        with self.assertRaises(AIError):
            self.service(failure).test('user')
        self.assertEqual(len(self.requests), 4)

    def test_long_retry_after_is_not_shortened(self):
        with self.assertRaises(AIError):
            self.service(lambda _: httpx.Response(429, headers={'retry-after': '60'}, json={})).test('user')
        self.assertEqual(len(self.requests), 2)

    def test_uncertain_timeout_keeps_reservation_and_does_not_retry(self):
        def timeout(request):
            raise httpx.ReadTimeout('sensitive', request=request)
        with self.assertRaises(AIError):
            self.service(timeout).test('user')
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.meter.rows[0]['charged_tokens'], 18000)
        self.assertEqual(self.meter.rows[0]['status'], 'uncertain')

    def test_no_tools_or_remote_url_escape(self):
        with self.assertRaises(ValueError):
            self.service().request('assistant', {'input': 'x', 'tools': [{'type': 'web_search'}]})
        self.assertFalse(self.requests)

    def test_output_limit_failure_still_records_usage(self):
        with self.assertRaises(AIError):
            self.service(lambda _: httpx.Response(200, json={'status': 'incomplete',
                'usage': {'input_tokens': 14, 'output_tokens': 2000}})).test('user')
        self.assertEqual(self.meter.rows[0]['charged_tokens'], 2014)

    def test_settings_change_after_count_prevents_generation(self):
        def handler(request):
            self.requests.append(request)
            self.meter.value['enabled']=False
            return httpx.Response(200,json={'input_tokens':14})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(AIError) as raised:
                Service(self.meter,client).test('user')
        self.assertEqual(raised.exception.code,'cancelled')
        self.assertEqual(len(self.requests),1)
        self.assertEqual(self.meter.rows[0]['charged_tokens'],0)

    def test_oversized_input_count_never_generates(self):
        with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'input_tokens':64001}))) as client:
            with self.assertRaises(AIError) as raised:Service(self.meter,client).test('user')
        self.assertEqual(raised.exception.code,'input_limit')
        self.assertEqual(self.meter.rows[0]['charged_tokens'],0)

    def test_total_transport_deadline_with_slow_provider(self):
        import asyncio
        from os_ai.service import BoundedTransport
        from unittest.mock import AsyncMock
        async def slow(*args,**kwargs):
            await asyncio.sleep(1)
        client=AsyncMock();client.__aenter__.return_value=client;client.post.side_effect=slow
        with patch('os_ai.service.httpx.AsyncClient',return_value=client):
            with self.assertRaises(httpx.ReadTimeout):BoundedTransport().post('https://example.test',timeout=.01)


if __name__ == '__main__':
    unittest.main()
