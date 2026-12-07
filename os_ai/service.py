"""The only OpenAI HTTP gateway; bounded text/vision Responses API requests."""
import copy
import os
import random
import time
import httpx
import asyncio
from .common import AIError, FEATURES, dumps, enabled, model_text, digest, now
from .store import Store

URL = "https://api.openai.com/v1"
QUOTA = {"insufficient_quota", "credit_balance_exhausted", "billing_hard_limit_reached",
         "organization_usage_limit_exceeded", "organization_spend_limit_exceeded", "project_spend_limit_exceeded"}

def credentials():
    key = os.getenv("OPENAI_API_KEY", "").strip()
    org = os.getenv("OPENAI_ORG_ID", "").strip()
    project = os.getenv("OPENAI_PROJECT_ID", "").strip()
    if not key or not org or not project:
        raise AIError("not_configured", "AI is not configured. Set OPENAI_API_KEY, OPENAI_ORG_ID and OPENAI_PROJECT_ID as server secrets for the organisation holding your activated API credits.")
    return {"Authorization": "Bearer " + key, "OpenAI-Organization": org, "OpenAI-Project": project,
            "Content-Type": "application/json"}

def response_text(payload):
    return "\n".join(str(c.get("text", "")) for item in payload.get("output", [])
                     if item.get("type") == "message" for c in item.get("content", [])
                     if c.get("type") == "output_text").strip()

class BoundedTransport:
    """A total deadline in addition to HTTPX's per-I/O inactivity timeout."""
    def post(self, url, *, timeout, **kwargs):
        async def send():
            async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=httpx.Timeout(timeout, connect=5)) as client:
                return await asyncio.wait_for(client.post(url, **kwargs), timeout=timeout)
        def run():
            try:
                return asyncio.run(send())
            except TimeoutError:
                raise httpx.ReadTimeout('AI request deadline exceeded.') from None
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return run()
        # Compatibility with existing async handlers that call a synchronous feature.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(run).result()

def connection_fingerprint(model):
    return digest([model, *(os.getenv(key, '') for key in ('OPENAI_API_KEY','OPENAI_ORG_ID','OPENAI_PROJECT_ID'))])

class Service:
    def __init__(self, store=None, client=None, sleep=time.sleep):
        self.store, self.client, self.sleep = store or Store(), client, sleep

    def status(self):
        config = self.store.config()
        configured = all(os.getenv(k, "").strip() for k in ("OPENAI_API_KEY", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"))
        tested = self.store.connection_state()
        connection = {k: v for k, v in tested.items() if k != 'fingerprint'} if tested.get('fingerprint') == connection_fingerprint(config['model']) else {'state': 'not_tested'}
        return {"rollout_enabled": enabled(), "credentials_configured": configured, "config": config,
                "connection": connection, "worker": self.store.worker_state(),
                "usage": self.store.usage(), "recent_requests": self.store.usage_history(),
                "credit_balance": None, "estimated_cost": None,
                "cost_note": "No verified model pricing configured. Token accounting is not your OpenAI credit balance."}

    def request(self, feature, payload, *, owner="system", cancelled=lambda: False):
        if feature not in FEATURES:
            raise ValueError("Unknown AI feature.")
        if not enabled():
            raise AIError("disabled", "AI rollout is disabled on this service.")
        config = self.store.config()
        if not config['enabled'] or not config['features'].get(feature):
            raise AIError('disabled', 'AI generation is disabled for this feature. Numerical reports remain available.')
        headers = credentials()
        payload = copy.deepcopy(payload)
        # No hosted tools, arbitrary provider URLs, remote conversations or hidden retrieval.
        if set(payload) - {"model", "input", "instructions", "text", "max_output_tokens", "store", "reasoning"}:
            raise ValueError("Unsupported AI request fields.")
        if len(dumps(payload)) > 12000000:
            raise AIError("input_limit", "The AI input is too large.")
        try:
            model = model_text(config["model"])
        except ValueError:
            raise AIError('model_unavailable', 'Choose a valid Responses API model in Developer → AI before generating commentary.') from None
        payload["model"], payload["store"] = model, False
        payload["max_output_tokens"] = min(int(payload.get("max_output_tokens") or config["max_output_tokens"]), config["max_output_tokens"])
        if payload["max_output_tokens"] < 128:
            raise ValueError("Output limit must be at least 128 tokens.")
        client = self.client or BoundedTransport()
        deadline = time.monotonic() + 100
        try:
            for attempt in range(2):
                if cancelled():
                    raise AIError("cancelled", "Request cancelled before the next AI step.")
                reservation, limits = self.store.reserve(feature, model, owner)
                payload['max_output_tokens'] = min(payload['max_output_tokens'], limits['max_output_tokens'])
                sent = False
                settled = False
                try:
                    count_payload = {k: v for k, v in payload.items() if k in {"model", "input", "instructions", "text", "reasoning"}}
                    counted = client.post(URL + "/responses/input_tokens", headers=headers, json=count_payload, timeout=15)
                    self._check(counted)
                    count = counted.json().get("input_tokens")
                    if type(count) is not int or count < 0:
                        raise AIError("invalid_response", "The provider did not return a valid input token count.")
                    if count > limits["max_input_tokens"]:
                        raise AIError("input_limit", "The selected context exceeds the per-request input limit. Select fewer sources or a shorter period.")
                    current = self.store.config()
                    if cancelled() or not enabled() or current != limits:
                        raise AIError("cancelled", "Request cancelled or AI settings changed before generation.")
                    sent = True
                    response = client.post(URL + "/responses", headers=headers, json=payload, timeout=40)
                    self._check(response)
                    result = response.json()
                    usage = result.get("usage") or {}
                    self.store.settle(reservation, status="completed", input_tokens=usage.get("input_tokens"),
                                      output_tokens=usage.get("output_tokens"), request_id=response.headers.get("x-request-id", ""))
                    settled = True
                    if result.get("status") != "completed" or not response_text(result):
                        raise AIError("incomplete", "The model did not complete a text answer. Increase the output limit or choose a compatible Responses model.")
                    if cancelled():
                        raise AIError("cancelled", "Request cancelled. An in-flight provider request may still use tokens.")
                    return result
                except AIError as exc:
                    if not settled:
                        definite_rejection = not sent or exc.code in {"credentials", "model_unavailable", "credits_exhausted", "rate_limit", "invalid_request"}
                        self.store.settle(reservation, status="failed", input_tokens=0 if definite_rejection else None,
                                          output_tokens=0 if definite_rejection else None, code=exc.code)
                    # Retry only an explicit temporary rejection; never repeat an uncertain generation.
                    if exc.code == "rate_limit" and attempt == 0 and time.monotonic() < deadline - 45:
                        delay = getattr(exc, "retry_after", 1)
                        if delay <= 5:
                            self.sleep(delay + random.random() / 4)
                            continue
                    raise
                except (httpx.HTTPError, ValueError, TypeError, KeyError):
                    self.store.settle(reservation, status="uncertain" if sent else "failed",
                                      input_tokens=None if sent else 0, output_tokens=None if sent else 0, code="transport_or_response")
                    raise AIError("upstream_unavailable", "The provider request failed or timed out. An uncertain generation is not automatically repeated; its reservation remains accounted for.") from None
        finally:
            pass  # Default transport owns/closes a bounded AsyncClient per HTTP call.

    @staticmethod
    def _check(response):
        if 200 <= response.status_code < 300:
            return
        try:
            code = (response.json().get("error") or {}).get("code", "")
        except (ValueError, AttributeError):
            code = ""
        if code in QUOTA:
            raise AIError("credits_exhausted", "OpenAI reports exhausted credits or a project/organisation limit. Review the linked organisation's billing settings. No purchase or recharge was attempted.")
        if response.status_code == 404 or code == "model_not_found":
            raise AIError("model_unavailable", "The configured model is unavailable to this project. Choose an accessible Responses API model.")
        if response.status_code in (401, 403):
            raise AIError("credentials", "The API project credentials or permissions were rejected. Check the organisation, project and key in Render.")
        if response.status_code == 429:
            exc = AIError("rate_limit", "OpenAI rate limited this request. Try again later.", True)
            try:
                exc.retry_after = max(1, float(response.headers.get("retry-after", "1")))
            except ValueError:
                exc.retry_after = 60
            raise exc
        if response.status_code == 400:
            raise AIError("invalid_request", "This model rejected the bounded Responses request. Check model compatibility and feature settings.")
        raise AIError("upstream_unavailable", "OpenAI is unavailable. Numerical reports and ordinary OS functions remain available.")

    def generate(self, feature, instructions, context, **kwargs):
        return self.request(feature, {"input": dumps(context), "instructions": instructions}, **kwargs)

    def test(self, owner):
        model = self.store.config()['model']
        try:
            payload = self.generate("connection_test", "Reply with OK.", {"connection_test": True}, owner=owner)
        except AIError as exc:
            self.store.save_connection_state(owner, {'state': 'failed', 'error_code': exc.code,
                'tested_at': now().isoformat(), 'fingerprint': connection_fingerprint(model)})
            raise
        self.store.save_connection_state(owner, {'state': 'verified', 'tested_at': now().isoformat(),
            'model': payload.get('model'), 'fingerprint': connection_fingerprint(model)})
        return {"ok": True, "model": payload.get("model"), "usage": payload.get("usage"),
                "message": "A real Responses request succeeded for the configured project. This does not verify its remaining credit balance."}

    def models(self):
        if not enabled():
            raise AIError('disabled', 'AI rollout is disabled.')
        try:
            with httpx.Client(follow_redirects=False, trust_env=False, timeout=10) as client:
                response = client.get(URL + '/models', headers=credentials())
                self._check(response)
                return sorted({model_text(item['id']) for item in response.json().get('data', [])[:1000]})
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise AIError('model_list_unavailable', 'Could not load project models. You can enter an accessible Responses model ID manually.') from None
