"""Verified Home projection of published Meta picks in sales-priority order."""
from collections import defaultdict
from html import escape
import json
import re
from uuid import NAMESPACE_URL, uuid5

from home_brief_calendar import shop_product_handle
from home_brief_opportunities import _check_catalogue_product, live_events
from supabase_backend import connect


COUNTRIES = {"AUS": "Australia", "USA": "USA", "CA": "Canada"}


def saved_picks(today):
    import home_meta_morning_brief as meta
    saved = meta.get_app_setting(meta.SETTING_KEY, ensure_schema_first=False)
    if not saved:
        return []
    edition = meta.parse_edition(json.dumps(saved), today, stored=True)
    events = live_events(today)
    mains = [item for item in edition.get("ad_recommendations", [])
             if item["market"] in COUNTRIES and "unavailable_reason" not in item
             and any(event.sport == item["sport"] and event.title == item["event_title"]
                     and ("ALL" in event.markets or item["market"] in event.markets)
                     for event in events)]
    if not mains:
        return []
    trials = [dict(main["secondary_product"], trial=True, sport_summary=main.get("sport_summary"))
              for main in mains if main.get("secondary_product")]
    candidates = mains + trials
    handles = [shop_product_handle(item["product_url"]) for item in candidates]
    products = defaultdict(list)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT shopify_product_id, handle, title, status, online_store_url, raw_json
                       FROM shopify_products WHERE handle = ANY(%s)""", (handles,))
        for product in cur.fetchall():
            products[product["handle"]].append(product)
    picks = {}
    for handle, item in zip(handles, candidates):
        if len(products[handle]) != 1:
            continue
        product = products[handle][0]
        pid = str(product["shopify_product_id"]).removeprefix("gid://shopify/Product/")
        if not re.fullmatch(r"[1-9][0-9]{0,19}", pid) or pid in picks:
            continue
        try:
            _check_catalogue_product(item, handle, product)
        except ValueError:
            continue
        picks[pid] = dict(item, product_id=pid, edition_date=edition["date"])
        if len(picks) == 5:
            break
    return list(picks.values())


def pick_key(item):
    # Stable across reloads, rank changes and re-publications of the same day's pick.
    identity = [item["edition_date"], item["product_id"], item["market"], item["sport"]]
    return str(uuid5(NAMESPACE_URL, "sports-cave:home-ad:" + json.dumps(identity)))


def table_html(picks, allow_ads):
    rows = []
    for rank, item in enumerate(picks[:5], 1):
        country = COUNTRIES[item["market"]]
        title = escape(item["product_title"])
        trial = " · Secondary trial" if item.get("trial") else ""
        fields = (("Event", "event_title"), ("", "sport_summary"), ("Why this product", "rationale"),
                  ("Performance", "performance_evidence"), ("Ad coverage", "ad_coverage_evidence"),
                  ("Suggested action", "action"), ("Secondary review", "secondary_reason"))
        copy = "".join(f'<p><strong>{label}</strong> {escape(item[key])}</p>'
                       for label, key in fields if item.get(key))
        disabled = "" if allow_ads else " disabled"
        rows.append(
            '<article class="sc-brief-row"><details>'
            f'<summary><span>{rank}. {title}<small class="sc-brief-secondary">'
            f'{escape(item["sport"])} · {country}{trial}</small></span></summary>'
            f'<div class="sc-brief-body"><div class="sc-brief-copy">{copy}</div></div></details>'
            '<div class="sc-brief-actions">'
            f'<button type="button" data-ad-product="{escape(item["product_id"])}" data-ad-country="{country}"'
            f' data-ad-pick="{pick_key(item)}" title="Queue {title} for {country}"{disabled}>Add to Queue</button></div>'
            '<div role="status" class="sc-ad-result"></div></article>')
    if not rows:
        rows.append('<p class="sc-legends-empty">No verified ad recommendations are available yet.</p>')
    manual = ""
    if allow_ads:
        rank = min(5, len(picks)) + 1
        manual = (
            '<div class="sc-manual sc-manual-ads"><article class="sc-brief-row sc-manual-new"><details>'
            f'<summary aria-label="{rank}. Add a new ad"><span>{rank}.</span> <b aria-hidden="true">+</b></summary>'
            '<div class="sc-brief-body"></div></details></article>'
            '<div role="status"></div><button type="button" hidden>Retry</button></div>')
    return ('<section class="sc-sports-stories sc-home-ads" aria-label="Ad recommendations">'
            '<h3>Ad recommendations</h3>' + "".join(rows) + '<div role="status"></div>' + manual + '</section>')
