"""Private publishing route used by the existing Morning Brief desktop handoff."""

from html import escape
import json
from urllib.parse import parse_qs

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse

from files_upload_api import FilesUploadError, _request_user, _same_origin
from home_brief_calendar import MARKETS, iso_day, matches_market
import home_meta_morning_brief as meta
import home_design_refresh as refresh
from home_morning_brief_actions import article_html
from home_sports_morning_brief import LOG, MAX_PAYLOAD, SETTING_KEY, archive_page, get_app_setting, parse_edition, publish
from sports_categories import CANONICAL_SPORT_CATEGORIES
import os_accounts
from home_brief_opportunities import DESIGN_POLICY, SPORTS_EDITORIAL_POLICY
from sports_sales_calendar import sydney_date

PATH = "/ops/morning-brief/publish"
HEADERS = {
    "Cache-Control": "private, no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
}


def _page(message="", status=200, *, form=False, meta_brief=False, refresh_brief=False):
    path = refresh.PATH if refresh_brief else meta.PATH if meta_brief else PATH
    title = "Designs to Refresh" if refresh_brief else "Meta Morning Brief" if meta_brief else "Morning Brief"
    limit = refresh.MAX_PAYLOAD if refresh_brief else meta.MAX_PAYLOAD if meta_brief else MAX_PAYLOAD
    instructions = (
        "Include date, report_date, roas, orders, actions, summary, recommendations: [], ad_format_version: 3 and ad_recommendations for every Live sport. For Home ad picks use AUS, USA or CA (Canada) only where the event supports that market. Include a main and secondary trial product with ad-coverage evidence, or explicit catalogue/review gaps. Optional insights cover Shopify, GA4, SEO and sports."
        if meta_brief else
        "Use the Sydney edition date and recommendations with title, recommendation, links, sport, "
        "markets, and confirmed start_date and end_date when available. Include the complete Sports Updates as full_brief. "
        "Include summary, up to three current rivalries and three design_recommendations, "
        "with subject, sales_rationale and opportunity_status. No market quotas; exclude the preceding seven days. Legacy submissions may use date and legends "
        "to add the section to today's published edition without changing Sports Updates. "
        + DESIGN_POLICY + " " + SPORTS_EDITORIAL_POLICY
    )
    if refresh_brief:
        instructions = ("Enter today's Sydney date and up to three verified candidates. "
                        "Performance and artwork review candidates are supported. "
                        f"{refresh.RECOMMENDATION_GUIDANCE}")
    body = f"<p>{escape(message)}</p>" if message else ""
    if form:
        body += (
            f'<form method="post" action="{path}">'
            f'<label for="brief">{title} JSON</label><br><p>{instructions}</p>'
            f'<textarea id="brief" name="brief" maxlength="{limit}" '
            'rows="14" cols="72" required></textarea><br>'
            '<button>Publish brief</button></form>'
        )
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f'<title>{title} publishing</title>'
        f'<main><h1>{title} publishing</h1>{body}'
        '<p><a href="/?page=dashboard">Sports Cave OS Home</a></p></main>',
        status_code=status,
        headers=HEADERS,
    )


async def publication(request):
    meta_brief = request.url.path == meta.PATH
    refresh_brief = request.url.path == refresh.PATH
    title = "Designs to Refresh" if refresh_brief else "Meta Morning Brief" if meta_brief else "Morning Brief"
    limit = refresh.MAX_PAYLOAD if refresh_brief else meta.MAX_PAYLOAD if meta_brief else MAX_PAYLOAD
    permitted = meta.can_view if meta_brief or refresh_brief else os_accounts.is_reporting_owner
    publisher = refresh.publish if refresh_brief else meta.publish if meta_brief else publish

    def page(message="", status=200, *, form=False):
        return _page(message, status, form=form, meta_brief=meta_brief, refresh_brief=refresh_brief)

    if request.method == "POST" and (not request.headers.get("origin") or not _same_origin(request)):
        return page("Invalid request origin.", 403)
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not permitted(user):
        return page("Sign in to Sports Cave OS as the owner with the required access.", 403)
    if request.method != "POST":
        return page(form=True)
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/x-www-form-urlencoded":
        return page("Expected a publication form.", 415)

    encoded = bytearray()
    async for chunk in request.stream():
        if len(encoded) + len(chunk) > limit * 12 + 6:
            return page("The brief is too long.", 413, form=True)
        encoded.extend(chunk)
    try:
        fields = parse_qs(encoded.decode("ascii"), strict_parsing=True, max_num_fields=1, errors="strict")
        raw = fields["brief"][0]
    except (KeyError, ValueError):
        return page("Invalid publication form.", 400, form=True)
    try:
        edition = await run_in_threadpool(publisher, raw, user)
    except ValueError as error:
        return page(str(error), 400, form=True)
    except Exception as error:
        LOG.warning("home_morning_brief_publish_failed type=%s", type(error).__name__)
        return page(f"The {title} could not be published. Try again.", 503, form=True)
    if not meta_brief and not refresh_brief and "recommendations" not in edition and "legends" in edition:
        return page(f"Published the {edition['date']} Legends Brief to Home.")
    return page(f"Published the {edition['date']} {title}.")


async def history(request):
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not os_accounts.is_reporting_owner(user):
        return JSONResponse({"error": "owner_required"}, status_code=403, headers=HEADERS)
    sport = request.query_params.get("sport")
    market = request.query_params.get("market")
    before = request.query_params.get("before")
    if sport not in CANONICAL_SPORT_CATEGORIES or market not in MARKETS:
        return JSONResponse({"error": "invalid_market_or_sport"}, status_code=400, headers=HEADERS)
    if before is not None:
        try:
            before = iso_day(before).isoformat()
        except ValueError:
            return JSONResponse({"error": "invalid_date"}, status_code=400, headers=HEADERS)
    today = sydney_date()
    try:
        entries, next_page = await run_in_threadpool(archive_page, today, before=before)
        if before is None:
            latest = await run_in_threadpool(get_app_setting, SETTING_KEY, ensure_schema_first=False)
            if latest and all(latest["date"] != entry["date"] for entry in entries):
                entries.insert(0, parse_edition(json.dumps(latest, ensure_ascii=False), today))
    except Exception as error:
        LOG.warning("home_brief_history_failed type=%s", type(error).__name__)
        return JSONResponse({"error": "history_unavailable"}, status_code=503, headers=HEADERS)
    allow_ads = os_accounts.can_access_page(user, "ads")
    html = []
    for entry in entries:
        articles = [article_html(item, allow_ads=allow_ads) for item in entry["recommendations"]
                    if item["sport"] == sport and matches_market(item, market)]
        if articles:
            label = iso_day(entry["date"]).strftime("%d %B %Y").lstrip("0")
            html.append(f'<section><h4>{label}</h4>{"".join(articles)}</section>')
    return JSONResponse({"html": "".join(html), "before": next_page}, headers=HEADERS)


async def results(request):
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not meta.can_view(user):
        return JSONResponse({"error": "owner_required"}, status_code=403, headers=HEADERS)
    period = request.query_params.get("period")
    if period not in meta.PERIODS:
        return JSONResponse({"error": "invalid_period"}, status_code=400, headers=HEADERS)
    data = await run_in_threadpool(meta.period_results, period, sydney_date(),
                                  force=request.query_params.get("refresh") == "1")
    return JSONResponse(data, headers=HEADERS)


async def refresh_history(request):
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not meta.can_view(user):
        return JSONResponse({"error": "owner_required"}, status_code=403, headers=HEADERS)
    ids = await run_in_threadpool(refresh.recent_ids, sydney_date())
    return JSONResponse({"excluded_product_ids": ids}, headers=HEADERS)


async def manual_ads(request):
    import home_manual_ads as manual
    queueing = False
    if not _same_origin(request) or (request.method == "POST" and not request.headers.get("origin")):
        return JSONResponse({"error": "Invalid request origin."}, status_code=403, headers=HEADERS)
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not user or not manual.permitted(user):
        return JSONResponse({"error": "Home owner access required."}, status_code=403, headers=HEADERS)
    try:
        if request.method == "GET":
            result = await run_in_threadpool(manual.read)
        else:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 65536:
                    raise ValueError("Draft too large.")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Expected an ad draft.")
            queueing = data.get("action") == "queue_pick"
            operation = manual.queue_pick if queueing else manual.save
            result = await run_in_threadpool(operation, user, data)
        return JSONResponse(result, headers=HEADERS)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=409 if isinstance(error, manual.Conflict) else 400,
                            headers=HEADERS)
    except Exception as error:
        LOG.warning("home_manual_ad_unavailable type=%s", type(error).__name__)
        message = ("Queue status unknown. Retry this row to check." if queueing
                   else "Could not confirm ad drafts. Retry to check.")
        return JSONResponse({"error": message}, status_code=503, headers=HEADERS)


def _design_accepted():
    # Refresh both displays only after the transaction committed. A display
    # failure must never convert a durable receipt into a failed submission.
    try:
        from product_upload_staff_queue import _HEADER_DISPLAYS
        from companion_display import invalidate
        _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
        invalidate()
    except Exception:
        LOG.warning("home_design_display_invalidation_failed", exc_info=True)


async def manual_designs(request):
    import home_manual_designs as manual
    if not _same_origin(request) or (request.method == "POST" and not request.headers.get("origin")):
        return JSONResponse({"error": "Invalid request origin."}, status_code=403, headers=HEADERS)
    try:
        user = await run_in_threadpool(_request_user, request, required_page="dashboard")
    except FilesUploadError:
        user = None
    if not os_accounts.is_reporting_owner(user):
        return JSONResponse({"error": "Owner access required."}, status_code=403, headers=HEADERS)
    try:
        if request.method == "POST":
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 65536:
                    raise ValueError("Draft too large.")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Expected a draft.")
            action = data.pop("action", None)
            if action == "create":
                result = await run_in_threadpool(manual.create, data, include_list=True)
            else:
                result = await run_in_threadpool(manual.change, action, data)
                if action == "enqueue":
                    _design_accepted()
        else:
            result = await run_in_threadpool(manual.read)
        return JSONResponse(result, headers=HEADERS)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=409 if isinstance(error, manual.Conflict) else 400,
                            headers=HEADERS)
    except Exception as error:
        LOG.warning("home_manual_design_unavailable type=%s", type(error).__name__)
        return JSONResponse({"error": "Status unknown. Reload Home to check before retrying."},
                            status_code=503, headers=HEADERS)


async def enqueue_design(request):
    if not request.headers.get('origin') or not _same_origin(request):
        return JSONResponse({'error': 'Invalid request origin.'}, status_code=403, headers=HEADERS)
    try:
        user = await run_in_threadpool(_request_user, request, required_page='dashboard')
    except FilesUploadError:
        user = None
    if not os_accounts.is_reporting_owner(user):
        return JSONResponse({'error': 'Owner access required.'}, status_code=403, headers=HEADERS)
    from morning_design_queue import enqueue_selected
    try:
        from uuid import UUID
        key = str(UUID(request.path_params['key']))
        added = await run_in_threadpool(enqueue_selected, key)
        _design_accepted()
        return JSONResponse({'added': added}, headers=HEADERS)
    except ValueError as error:
        return JSONResponse({'error': str(error)}, status_code=409, headers=HEADERS)
    except Exception as error:
        LOG.warning('home_design_enqueue_failed type=%s', type(error).__name__)
        return JSONResponse({'error': 'Queue unavailable. Try again.'}, status_code=503, headers=HEADERS)


from home_refresh_queue import api as refresh_queue_api

ROUTES = [('/ops/design-refresh/queue', refresh_queue_api, ('GET', 'POST')),
          (PATH, publication, ("GET", "POST")),
          ("/ops/home/manual-designs", manual_designs, ("GET", "POST")),
          ("/ops/home/manual-ads", manual_ads, ("GET", "POST")),
          ('/ops/morning-brief/designs/{key}/enqueue', enqueue_design, ('POST',)),
          (meta.PATH, publication, ("GET", "POST")),
          (refresh.PATH, publication, ("GET", "POST")),
          ("/ops/design-refresh/history", refresh_history, ("GET",)),
          (meta.RESULTS_PATH, results, ("GET",)),
          ("/ops/morning-brief/history", history, ("GET",))]
