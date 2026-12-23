"""Order evidence must be actionable without exporting supplier/customer data."""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
import orders_artwork_recovery as recovery
import prodigi_preparation as prep
from recovery_signals import checkpoint


def feed(monkeypatch, **updates):
    row = dict(unit="1", status="Needs review", precedence=2, signin=False, repair=None,
               supplier=None, verified=False, lookup=None, lookup_message=None,
               updated_at=datetime.now(timezone.utc), failure_at=None, diagnostic="",
               stage="api.artwork", api_phase="patch_intent", original_reads=3, saved_reads=3,
               original_reason="short_body", saved_reason="different_bytes",
               api_failure="Supplier original repeatedly differs from the archived JPG; automatic writes stopped.")
    row.update(updates)
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, "read_connection", lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, "enabled", lambda: True)
    job, = diagnostics.feed(None, [])["jobs"]
    sql, _ = cursor.execute.call_args.args
    assert sql.lstrip().startswith("SELECT") and cursor.execute.call_count == 1
    assert "original_read_mismatch,last_read,reason" in sql
    assert "saved_read_mismatch,last_read,reason" in sql
    result = checkpoint("orders", job)
    assert not result["recoverable"] and not result["dispatch"]
    assert "private-fixture" not in str(result)
    return result["evidence"]


@pytest.mark.parametrize("profile, expected", [(b"", "Missing embedded ICC"),
                                               (b"bad", "Invalid embedded ICC")])
def test_profile_failure(monkeypatch, profile, expected):
    message = recovery.INVALID if profile else recovery.COLOUR
    labels = feed(monkeypatch, stage="dashboard_qa", verified=True,
                  qa_failure=message + " private-fixture", diagnostic=message)
    assert labels == ["Colour profile check", expected, "Supplier original verified"]


@pytest.mark.parametrize("reason, expected", [
    ("declared_size", "Supplier declared size mismatch"),
    ("short_body", "Short supplier response"),
    ("different_bytes", "Supplier checksum mismatch"),
    ("oversized_body", "Oversized supplier response"),
])
def test_current_read_only(monkeypatch, reason, expected):
    assert feed(monkeypatch, original_reason=reason) == [expected]
    assert feed(monkeypatch, saved_reason=reason,
                api_failure="Supplier saved repeatedly differs from the archived JPG; automatic writes stopped.") == [expected]


@pytest.mark.parametrize("updates", [dict(original_reads=2), dict(api_failure=None),
                                    dict(original_reason="private-fixture"), dict(verified=True)])
def test_stale_unknown_or_unconfirmed(monkeypatch, updates):
    assert not set(feed(monkeypatch, **updates)).intersection(diagnostics.READ_CAUSES.values())



def test_review_does_not_stop_next_case():
    from recovery_signals import observe, candidate
    now = int(datetime.now(timezone.utc).timestamp())
    first = checkpoint("orders", dict(id="1", state="failed", percent=65,
        stage="Checking dashboard QA", order_evidence=["Missing embedded ICC"],
        updated_at=datetime.now(timezone.utc).isoformat()))
    state = dict(started=now)
    feed = dict(enabled=True, online=True, jobs=[first])
    observe(state, {"orders": feed}, now)
    held = candidate(state, now)
    held.update(status="Needs human review", sent=first)
    feed["jobs"].append(dict(first, id="2", evidence=["Invalid embedded ICC"]))
    observe(state, {"orders": feed}, now + 1)
    assert candidate(state, now + 1)["latest"]["id"] == "2"
    assert held["status"] == "Needs human review"


def test_empty_supplier(monkeypatch):
    assert feed(monkeypatch, original_reason='declared_size', empty_original=True) == ['Empty supplier original']
    assert feed(monkeypatch, original_reason='short_body', empty_original=True) == ['Short supplier response']
    assert feed(monkeypatch, original_reason='declared_size', empty_original=True,
                api_failure='Supplier saved repeatedly differs from the archived JPG; automatic writes stopped.') == ['Supplier checksum mismatch']
    assert 'Empty supplier original' not in feed(monkeypatch, original_reason='declared_size',
                                                 empty_original=True, verified=True)
