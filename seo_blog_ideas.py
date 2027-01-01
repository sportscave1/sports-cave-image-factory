"""Blog Ideas and the daily Journal handoff. Companion owns the schedule and evidence research."""
import json
import re

import seo_blog_workflow as blog
from sports_sales_calendar import sydney_date
from supabase_backend import connect

KEY = "seo_blog:weekly_ideas"
FORMATS = ("how-to", "collector guide", "gift guide", "story behind an edition", "timely sports story")
LIMITS = {"title": 160, "question": 240, "evidence": 400, "target_title": 160, "gsc_query": 200}
TARGET = re.compile(r"https://(?:www\.)?sportscaveshop\.com/(?:products|collections)/[a-zA-Z0-9_-]+/?")
CONTEXT = {"destination": "seo_blog", "operation": "context"}
AUDIENCE = re.compile(
    r"\b(?:GSC|Search Console|GA4|Google Trends|Meta|Shopify|clicks?|sessions?|views?|readers?|"
    r"searches|impressions?|customers?|buyers?|enquiries|reviews?|questions?|orders?)\b", re.I
)


def _text(value, limit, *, optional=False):
    if (not isinstance(value, str) or len(value) > limit or (not optional and not value.strip())
            or not value.isprintable() or re.search(r"[\w.+-]+@[\w.-]+|[<>]", value)):
        raise ValueError("Use short, single-line Blog fields without personal details or markup.")
    return value.strip()


def _identity(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def _validate(edition, today):
    if (set(edition) != {"destination", "operation", "date", "ideas", "source_gaps"}
            or edition.get("operation") not in ("initial", "replace", "daily")
            or (edition["operation"] == "replace" and today.weekday() != 4)
            or edition.get("date") != today.isoformat()):
        raise ValueError("Supply today's Sydney date and a supported Blog Ideas operation.")
    rows, gaps = edition["ideas"], edition["source_gaps"]
    if not isinstance(rows, list) or len(rows) > 5 or not isinstance(gaps, list) or len(gaps) > 12:
        raise ValueError("Supply up to five ranked Blog ideas and twelve coverage gaps.")
    if edition["operation"] == "daily" and len(rows) != 1:
        raise ValueError("Supply exactly one verified daily idea.")
    ideas = []
    for row in rows:
        if (not isinstance(row, dict) or set(row) != set(LIMITS) | {"format", "target_url", "available"}
                or row["format"] not in FORMATS or row["available"] is not True
                or not TARGET.fullmatch(_text(row["target_url"], 512))):
            raise ValueError("Each idea needs a supported format and a verified available storefront target.")
        idea = {**row, **{k: _text(row[k], n, optional=k == "gsc_query") for k, n in LIMITS.items()}}
        if (not idea["question"].endswith("?") or not _identity(idea["question"])
                or not _identity(idea["title"]) or not AUDIENCE.search(idea["evidence"])
                or not re.search(r"\d", idea["evidence"])):
            raise ValueError("Provide a title, reader question and dated audience evidence.")
        if idea["format"] == "timely sports story" and not re.search(
                r"\b(?:sports updates?|sports (?:morning )?brief|daily brief)\b", idea["evidence"], re.I):
            raise ValueError("Name the Sports Updates brief and independent reader evidence for timely stories.")
        if blog.prohibited_customer_vocabulary_fields({
            "working_article_title": idea["title"], "fan_questions": [idea["question"]],
            "target_title": idea["target_title"],
        }):
            raise ValueError("Use Sports Cave collector and wall-art language.")
        ideas.append(idea)
    return {"date": edition["date"], "ideas": ideas, "source_gaps": [_text(g, 200) for g in gaps]}


def _read(cur, *, lock=False):
    cur.execute("SELECT value FROM app_settings WHERE key=%s" + (" FOR UPDATE" if lock else ""), (KEY,))
    return (cur.fetchone() or {}).get("value") or {}


def current():
    from database_read_pool import display_connection
    with display_connection(connect) as conn, conn.cursor() as cur:
        return _read(cur).get("current")


def _project_titles(cur):
    # A first run can precede the first visit to Blog projects and its additive schema setup.
    cur.execute("SELECT to_regclass('seo_blog_projects_v2') IS NOT NULL AS ready")
    if not cur.fetchone()["ready"]:
        return []
    cur.execute("""SELECT title FROM seo_blog_projects_v2
                   WHERE workspace_key=%s AND title <> '' ORDER BY updated_at DESC""",
                (blog.WORKSPACE_KEY,))
    return [row["title"] for row in cur.fetchall()]


def deliver(edition, claims=None):
    """Owner-only connector entry. Atomically swap the list and retain compact exclusions."""
    if not isinstance(edition, dict) or edition.get("destination") != "seo_blog":
        raise ValueError("Expected Blog Ideas.")
    if edition.get("operation") in ("daily", "daily_context"):
        from seo_daily_journal import deliver_daily
        return deliver_daily(edition, claims)
    batch = None if edition == CONTEXT else _validate(edition, sydney_date())
    with connect() as conn, conn.cursor() as cur:
        if batch is not None:
            cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES (%s,'{}'::jsonb,now())
                           ON CONFLICT (key) DO NOTHING""", (KEY,))
        state = _read(cur, lock=batch is not None)
        previous = state.get("current") or {}
        exclusions = state.get("exclusions", [])
        if batch is None:
            return {"destination": "seo_blog", "current": previous, "exclusions": exclusions,
                    "project_titles": _project_titles(cur)}
        if previous == batch:
            return {"destination": "seo_blog", "current": previous}
        if edition["operation"] == "initial" and previous:
            raise ValueError("Initial delivery is only available before the first shortlist.")
        if previous.get("date", "") >= batch["date"]:
            raise ValueError("A different Blog shortlist is already saved for this date.")
        excluded = [{"title": r["title"], "question": r["question"]}
                    for r in previous.get("ideas", [])] + exclusions
        seen = {_identity(text) for row in excluded for text in row.values()}
        seen.update(_identity(title) for title in _project_titles(cur))
        for idea in batch["ideas"]:
            keys = {_identity(idea["title"]), _identity(idea["question"])}
            if keys & seen:
                raise ValueError("Remove repeated Blog topics and resubmit the remaining ranked ideas.")
            seen.update(keys)
        # Only the current list is displayed. Saved projects have an independent lifecycle.
        cur.execute("UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s",
                    (json.dumps({"current": batch, "exclusions": excluded[:60]}), KEY))
    return {"destination": "seo_blog", "current": batch}
