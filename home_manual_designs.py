"""Owner-only ordered Home drafts. No edition, worker or publishing side effects."""
import json
from uuid import UUID, uuid5, NAMESPACE_URL

import morning_design_queue as queue
from home_sports_morning_brief import _text
from sports_sales_calendar import sydney_date

KEY = "home_manual_designs_v1"
MARKETS = {"Australia": "AUS", "USA": "USA", "Canada": "CAN"}
FIELDS = {"title": 160, "hook": 400, "market": 16, "details": 10000}
CREATE_INPUT = {
    "type": "object", "additionalProperties": False,
    "required": ["request_id", *FIELDS],
    "properties": {
        "request_id": {"type": "string", "format": "uuid"},
        **{field: {"type": "string", "minLength": 1, "maxLength": size}
           for field, size in FIELDS.items()},
        "market": {"type": "string", "enum": list(MARKETS)},
    },
}


class Conflict(ValueError):
    pass


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise ValueError("Expected a UUID.") from None


def _fields(data):
    fields = {name: _text(data.get(name), size, name) for name, size in FIELDS.items()}
    if fields["market"] not in MARKETS:
        raise ValueError("Choose Australia, USA or Canada.")
    return fields


def _rows(cur, *, lock=False):
    if lock:
        cur.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(%s,'[]'::jsonb,now()) "
                    "ON CONFLICT(key) DO NOTHING", (KEY,))
    cur.execute("SELECT value FROM app_settings WHERE key=%s" + (" FOR UPDATE" if lock else ""), (KEY,))
    row = cur.fetchone()
    return row["value"] if row else []


def _save(cur, rows):
    cur.execute("UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s RETURNING value",
                (json.dumps(rows), KEY))
    if cur.fetchone()["value"] != rows:
        raise RuntimeError("Draft readback failed")


def read():
    with queue.connect() as conn, conn.cursor() as cur:
        return {"drafts": _rows(cur)}


def _receipt(cur, key):
    cur.execute("SELECT id,stage FROM morning_design_jobs WHERE id=%s AND section='manual'", (key,))
    job = cur.fetchone()
    if job:
        return {"job_id": str(job["id"]), "stage": queue.LABELS[job["stage"]]}


def create(data, *, include_list=False):
    if set(data) != set(CREATE_INPUT["required"]):
        raise ValueError("Supply a request ID and all design fields.")
    key = str(uuid5(NAMESPACE_URL, "sports-cave:manual:" + _uuid(data["request_id"])))
    draft = dict(id=key, revision=1, **_fields(data))
    with queue.connect() as conn, conn.cursor() as cur:
        rows = _rows(cur, lock=True)
        existing = next((row for row in rows if row["id"] == key), None)
        if existing and existing != draft:
            raise Conflict("Request ID already used. Reload to review the saved design.")
        if not existing:
            if _receipt(cur, key):
                raise Conflict("This request was already queued.")
            rows.append(draft)
            _save(cur, rows)
        result = {"draft": draft, "queued": False}
        if include_list:
            result["drafts"] = rows
        return result


def change(action, data):
    expected = {"id", "revision"}
    if action == "update":
        expected.update(FIELDS)
    if action not in ("update", "enqueue") or set(data) != expected or type(data["revision"]) is not int:
        raise ValueError("Invalid draft operation.")
    key = _uuid(data["id"])
    with queue.connect() as conn, conn.cursor() as cur:
        # The draft lock serializes acceptance and the job primary key protects
        # retries. Inserting a new waiting row needs no desktop heartbeat lock.
        rows = _rows(cur, lock=True)
        draft = next((row for row in rows if row["id"] == key), None)
        if not draft and action == "enqueue":
            receipt = _receipt(cur, key)
            if receipt:
                return dict(added=False, drafts=rows, **receipt)
        if not draft or draft["revision"] != data["revision"]:
            raise Conflict("Design changed or already queued. Reload to review the latest version.")
        if action == "update":
            draft.update(_fields(data), revision=draft["revision"] + 1)
            _save(cur, rows)
            return {"draft": draft, "queued": False, "drafts": rows}

        item = {"title": draft["title"], "markets": [MARKETS[draft["market"]]],
                "recommendation": f"Moment or hook: {draft['hook']}\n\n{draft['details']}"}
        if _receipt(cur, key):
            raise Conflict("A job already exists. Check Design Studio.")
        queue.insert_suggestion(cur, sydney_date().isoformat(), "manual", item, key=key)
        receipt = _receipt(cur, key)
        if not receipt or receipt["job_id"] != key:
            raise RuntimeError("Queue acceptance unconfirmed")
        # A pending job is accepted. An unconfirmed write rolls back both changes.
        rows.remove(draft)
        _save(cur, rows)
        return dict(added=True, drafts=rows, **receipt)
