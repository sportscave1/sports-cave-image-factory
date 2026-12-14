"""Ordered owner ad drafts independent of the daily Meta edition."""
import json
import re
from uuid import UUID

import os_accounts
from home_ad_recommendations import COUNTRIES
from home_sports_morning_brief import _text
from supabase_backend import connect

KEY = "home_manual_ads_v1"
RECEIPT = KEY + ":accepted:"


class Conflict(ValueError):
    pass


def permitted(user):
    from product_upload_staff_queue import can_control_queues
    return (os_accounts.is_reporting_owner(user) and os_accounts.can_access_reporting(user)
            and os_accounts.can_access_page(user, "ads") and can_control_queues(user))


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
        raise RuntimeError("Ad draft readback failed")


def read():
    with connect() as conn, conn.cursor() as cur:
        return {"drafts": _rows(cur)}


def product(choices, selector):
    match = re.fullmatch(r"id::(?:gid://shopify/Product/)?([1-9][0-9]{0,19})", str(selector))
    if not match:
        raise ValueError("Select a catalogue product.")
    pid = match[1]
    matches = [r for r in choices if r["identity"] in ("id::" + pid, "id::gid://shopify/Product/" + pid)]
    if (len(matches) != 1 or matches[0]["identity"] != selector or
            str(matches[0]["row"].get("shopify_product_id")).removeprefix("gid://shopify/Product/") != pid):
        raise ValueError("No unique catalogue match. Select the product again.")
    return pid, matches[0]["label"]


def target(data):
    if (not isinstance(data, dict) or set(data) != {"id", "revision"}
            or type(data["revision"]) is not int or data["revision"] < 1):
        raise ValueError("Invalid ad draft.")
    return str(UUID(str(data["id"]))), data["revision"]


def save(user, data):
    from ads_companion_quick_add import records
    action = data.get("action")
    creating = action == "create"
    expected = {"action", "product", "market"} | ({"request_id"} if creating else {"id", "revision"})
    if action not in ("create", "update") or set(data) - {"details"} != expected:
        raise ValueError("Invalid ad draft operation.")
    if data["market"] not in COUNTRIES.values():
        raise ValueError("Choose Australia, USA or Canada.")
    if creating:
        key, revision = str(UUID(str(data["request_id"]))), 0
    else:
        key, revision = target({field: data[field] for field in ("id", "revision")})
    details = data.get("details", "")
    if not isinstance(details, str):
        raise ValueError("Invalid details.")
    pid, label = product(records(user), data["product"])
    draft = dict(id=key, revision=revision + 1, product_id=pid, title=label, market=data["market"],
                 details=_text(details, 10000, "Details") if details.strip() else "")
    with connect() as conn, conn.cursor() as cur:
        rows = _rows(cur, lock=True)
        old = next((r for r in rows if r["id"] == key), None)
        if creating and not old:
            cur.execute("SELECT key FROM app_settings WHERE key=%s", (RECEIPT + key,))
            if cur.fetchone():
                raise Conflict("This draft was already queued.")
            rows.append(draft)
        elif old and old["revision"] == revision:
            old.update(draft)
        elif old != draft:
            raise Conflict("Draft changed or already queued. Reload Home to review it.")
        _save(cur, rows)
        return dict(draft=draft, drafts=rows, queued=False)


def accept(cur, reference, job, job_id, inserted):
    """Called only inside the existing Ads transaction after job readback."""
    key, revision = target(reference)
    rows = _rows(cur, lock=True)
    draft = next((r for r in rows if r["id"] == key), None)
    receipt = dict(id=key, revision=revision, job_id=job_id)
    if not inserted:
        cur.execute("SELECT value FROM app_settings WHERE key=%s", (RECEIPT + key,))
        saved = cur.fetchone()
        if saved and saved["value"] == receipt:
            return receipt
        raise Conflict("This submission already belongs to another selection.")
    if (not draft or draft["revision"] != revision or job.get("upload") != job_id
            or job.get("source") != "new_ads" or job.get("country") != draft["market"]
            or job.get("product_gid") != "gid://shopify/Product/" + draft["product_id"]):
        raise Conflict("Ad draft changed or already queued. Reload Home to review it.")
    cur.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())",
                (RECEIPT + key, json.dumps(receipt)))
    rows.remove(draft)
    _save(cur, rows)
    return receipt
