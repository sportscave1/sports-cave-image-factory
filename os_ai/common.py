"""Small, dependency-free contracts shared by the UI, service and worker."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import hashlib
import json
import os
import re
import uuid

SYDNEY = ZoneInfo("Australia/Sydney")
SCOPE = "sports-cave"  # Existing single-business deployment; never accepted from a request.
FEATURES = ("assistant", "brief", "planning", "ad_review", "seo", "recorder", "connection_test")
DEFAULT_CONFIG = {
    "enabled": False, "model": "", "features": {name: False for name in FEATURES},
    "daily_token_limit": 0, "max_input_tokens": 16000, "max_output_tokens": 2000,
    "requests_per_minute": 6, "concurrency": 2,
}
SECRET = re.compile(r"(?:Bearer\s+\S+|(?:sk-|ghp_|xoxb-)[A-Za-z0-9_-]{10,}|eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]+)", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,99}\Z")

class AIError(RuntimeError):
    def __init__(self, code, message, retryable=False):
        super().__init__(message)
        self.code, self.retryable = code, retryable

def now():
    return datetime.now(timezone.utc)

def dumps(value):
    return json.dumps(value, default=lambda v: str(v) if isinstance(v, (Decimal, datetime, date, uuid.UUID)) else None,
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)

def digest(value):
    return hashlib.sha256(dumps(value).encode()).hexdigest()

def identifier(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise ValueError("Invalid record identifier.") from None

def text(value, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Enter text between 1 and {limit} characters.")
    if SECRET.search(value):
        raise ValueError("Remove credentials from this text before continuing.")
    return value.strip()

def model_text(value):
    if not isinstance(value, str) or not MODEL.fullmatch(value):
        raise ValueError("Choose a valid Responses API model ID.")
    return value

def redacted(value):
    if isinstance(value, dict):
        return {k: redacted(v) for k, v in value.items() if not re.search(
            r"password|secret|token|authorization|email|customer_name|internal_notes|raw", k, re.I)}
    if isinstance(value, list):
        return [redacted(v) for v in value]
    if isinstance(value, str):
        return EMAIL.sub("[email omitted]", SECRET.sub("[credential omitted]", value))
    return value

def enabled():
    return os.getenv("SPORTS_CAVE_AI_ENABLED", "").lower() in {"1", "true"}

def period(start=None, end=None, *, clock=None):
    today = (clock or now()).astimezone(SYDNEY).date()
    end = date.fromisoformat(str(end)) if end else today - timedelta(days=1)
    start = date.fromisoformat(str(start)) if start else end
    if start > end or (end - start).days > 30 or end >= today:
        raise ValueError("Choose 1–31 completed Sydney calendar days.")
    return {"start": start.isoformat(), "end": end.isoformat(), "timezone": "Australia/Sydney",
            "start_utc": datetime.combine(start, datetime.min.time(), SYDNEY).astimezone(timezone.utc).isoformat(),
            "end_utc": datetime.combine(end + timedelta(days=1), datetime.min.time(), SYDNEY).astimezone(timezone.utc).isoformat()}

def validate_config(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT_CONFIG):
        raise ValueError("Invalid AI configuration fields.")
    if not isinstance(value["enabled"], bool):
        raise ValueError("Enabled must be a boolean.")
    if value["model"]:
        model_text(value["model"])
    if set(value["features"]) != set(FEATURES) or any(type(v) is not bool for v in value["features"].values()):
        raise ValueError("Invalid feature configuration.")
    for key, lo, hi in (("daily_token_limit", 0, 100000000), ("max_input_tokens", 256, 64000),
                        ("max_output_tokens", 128, 16000), ("requests_per_minute", 1, 60), ("concurrency", 1, 8)):
        if type(value[key]) is not int or not lo <= value[key] <= hi:
            raise ValueError(f"Invalid {key}.")
    return value
