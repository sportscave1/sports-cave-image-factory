"""Bounded local business readers; no external provider calls, writes, SQL input or PII."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from .common import AIError, now, period, redacted
from .security import Access
from .store import Store

TOOLS = {
    "sales": {"route": "Orders", "link": "?page=Orders", "description": "Stored order totals, orders and refund status by currency and market"},
    "products": {"route": "Edition Ops", "link": "?page=Edition%20Ops", "description": "Ordered product units and current edition inventory"},
    "advertising": {"route": "Meta Review", "link": "?page=Meta%20Review", "description": "Stored Meta advertising metrics by account, campaign and ad"},
    "crm": {"route": "Email", "link": "?page=Email", "description": "Internal support follow-ups and tasks; no email bodies or customer notes"},
    "crm_activity": {"route": "CRM Reports", "link": "?page=CRM%20Reports", "description": "CRM delivery and customer-event counts without recipient identities"},
    "operations": {"route": "Worker Health", "link": "?page=Worker%20Health", "description": "Order allocation exceptions"},
    "integrations": {"route": "Worker Health", "link": "?page=Worker%20Health", "description": "Stored sync outcomes and source freshness"},
}
MAX_ROWS = 10000

def number(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else None
    except (InvalidOperation, TypeError, ValueError):
        return None

def ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None

def freshness(rows, key="synced_at"):
    stamps = [str(r[key]) for r in rows if r.get(key)]
    return {"oldest_sync": min(stamps) if stamps else None, "latest_sync": max(stamps) if stamps else None,
            "complete_source_coverage_verified": False,
            "note": "Saved OS data only; a recent row does not prove complete provider coverage."}

def compact_evidence(value):
    """Keep aggregate metrics and bounded examples; never send entire record lists."""
    if isinstance(value, dict):
        result = {key: compact_evidence(item) for key, item in value.items() if key != 'records'}
        limited = {key: {'included': 10, 'available_in_snapshot': len(item)}
                   for key, item in value.items() if isinstance(item, list) and len(item) > 10 and key != 'records'}
        if limited:
            result['model_context_limits'] = limited
        return result
    if isinstance(value, list):
        return [compact_evidence(item) for item in value[:10]]
    return value

def sales_metrics(rows):
    groups = defaultdict(lambda: {"orders": 0, "order_total_revenue": Decimal(0), "missing_amounts": 0,
                                  "refund_status_orders": 0, "refund_amount": None, "net_revenue": None})
    excluded = 0
    for row in rows:
        if row.get("cancelled_at") or row.get("test_order") is True or str(row.get("financial_status", "")).lower() not in {"paid", "partially_paid", "partially_refunded", "refunded"}:
            excluded += 1
            continue
        key = (row.get("currency") or "UNKNOWN", row.get("market") or "UNKNOWN")
        group = groups[key]
        group["orders"] += 1
        amount = number(row.get("total_price"))
        if amount is None:
            group["missing_amounts"] += 1
        else:
            group["order_total_revenue"] += amount
        group["refund_status_orders"] += int("refund" in str(row.get("financial_status", "")).lower())
    result = []
    for (currency, market), group in sorted(groups.items()):
        if group["missing_amounts"] or currency == 'UNKNOWN':
            group["order_total_revenue"] = None
        group["aov"] = ratio(group["order_total_revenue"], group["orders"]) if group["order_total_revenue"] is not None else None
        result.append({"currency": currency, "market": market, **group})
    # Currency totals must be weighted by order count, never average group AOVs.
    currencies = []
    for currency in sorted({g["currency"] for g in result}):
        subset = [g for g in result if g["currency"] == currency]
        count = sum(g["orders"] for g in subset)
        revenue = None if any(g["order_total_revenue"] is None for g in subset) else sum(g["order_total_revenue"] for g in subset)
        currencies.append({"currency": currency, "orders": count, "order_total_revenue": revenue,
                           "aov": ratio(revenue, count) if revenue is not None else None,
                           "refund_status_orders": sum(g["refund_status_orders"] for g in subset),
                           "refund_amount": None, "net_revenue": None})
    missing_amounts = sum(g['missing_amounts'] for g in result)
    unknown_currency_orders = sum(g['orders'] for g in result if g['currency'] == 'UNKNOWN')
    incomplete = bool(missing_amounts or unknown_currency_orders)
    warnings = ["Complete refund amounts and refund-event dates are not stored consistently; net revenue is unavailable."]
    if incomplete:
        warnings.append(f"Partial financial coverage: {missing_amounts} eligible orders lack an amount; {unknown_currency_orders} lack a currency. Populated currency totals cover only those records; complete revenue, AOV and financial period comparisons are unavailable.")
    return {"by_currency": currencies, "by_market": result, "excluded_orders": excluded,
            "financial_coverage_incomplete": incomplete, "missing_amount_orders": missing_amounts,
            "unknown_currency_orders": unknown_currency_orders,
            "definitions": "Order-total revenue includes tax/shipping/discounts as stored, before refund deductions. AOV = order-total revenue / eligible orders. Cancelled, test and unpaid orders excluded. Partial payments are order totals, not collected cash.",
            "missing": warnings}

def advertising_metrics(rows):
    dimensions = ("account_id", "currency", "timezone_name")
    def aggregate(keys):
        groups = {}
        for row in rows:
            key = tuple(str(row.get(k) or "UNKNOWN") for k in keys)
            group = groups.setdefault(key, {**dict(zip(keys, key)), "spend": Decimal(0), "purchases": Decimal(0),
                                            "attributed_revenue": Decimal(0), "impressions": Decimal(0), "clicks": Decimal(0),
                                            "missing_metrics": set()})
            for dest, src in (("spend", "spend"), ("purchases", "purchases"), ("attributed_revenue", "purchase_value"),
                              ("impressions", "impressions"), ("clicks", "clicks")):
                value = number(row.get(src))
                if value is None:
                    group["missing_metrics"].add(dest)
                else:
                    group[dest] += value
        for group in groups.values():
            for key in group["missing_metrics"]:
                group[key] = None
            if group['currency'] == 'UNKNOWN':
                group['spend'] = group['attributed_revenue'] = None
                group['missing_metrics'].add('currency')
            group["missing_metrics"] = sorted(group["missing_metrics"])
            group["cpa"] = ratio(group["spend"], group["purchases"]) if group["spend"] is not None else None
            group["attributed_roas"] = ratio(group["attributed_revenue"], group["spend"]) if group["attributed_revenue"] is not None else None
        return sorted(groups.values(), key=lambda g: g["spend"] or Decimal(0), reverse=True)
    ad_rows = aggregate((*dimensions, 'campaign_id', 'ad_id', 'ad_name'))
    rankings = []
    for account in sorted({r['account_id'] for r in ad_rows}):
        candidates = sorted([r for r in ad_rows if r['account_id']==account and r['attributed_roas'] is not None], key=lambda r:r['attributed_roas'])
        rankings.append({'account_id': account, 'lowest_observed_roas': candidates[:5], 'highest_observed_roas': list(reversed(candidates[-5:]))})
    return {"platform": "Meta", "by_account": aggregate(dimensions),
            "by_campaign": aggregate((*dimensions, "campaign_id", "campaign_name"))[:50],
            "by_ad": aggregate((*dimensions, "campaign_id", "ad_id", "ad_name"))[:50],
            "breakdown_limit": 50,
            "creative_comparisons": rankings[:10],
            "definitions": "CPA = spend / attributed purchases; ROAS = attributed purchase value / spend. Zero denominator = unavailable. These are Meta-attributed conversions, not store revenue.",
            "attribution_window": "Not persisted consistently by the existing sync; unknown. Do not assume 7-day click or 1-day view.",
            "sample_warning": "Ad rankings are descriptive only. Review purchases, spend and impressions; no statistical significance or profitability threshold is assumed.",
            "missing": ["Google Ads, cross-platform totals and a verified historical attribution window are unavailable.",
                        "Meta daily rows use each ad account's timezone; they cannot be rebucketed into Sydney days from daily aggregates."]}

class BusinessTools:
    def __init__(self, store=None, access=None):
        self.store, self.access = store or Store(), access or Access()

    def rows(self, sql, args=()):
        with self.store.db() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            rows = conn.execute(sql, args).fetchall()
        if len(rows) > MAX_ROWS:
            raise AIError("source_limit", "Source exceeds 10,000 rows. Choose a shorter reporting period.")
        return rows

    def call(self, user_id, name, args):
        if name not in TOOLS or not isinstance(args, dict) or set(args) - {"start", "end"}:
            raise ValueError("Unknown tool or arguments.")
        spec = TOOLS[name]
        self.access.require(user_id, spec["route"])
        selected = period(**args)
        result = {"tool": name, "period": selected, "retrieved_at": now().isoformat(),
                  "link": spec["link"], "status": "available"}
        try:
            result.update(getattr(self, "_" + name)(selected))
            sync = result.get('freshness', {}).get('latest_sync')
            if sync:
                from datetime import datetime
                result['freshness']['last_sync_before_period_close'] = datetime.fromisoformat(sync.replace('Z','+00:00')) < datetime.fromisoformat(selected['end_utc'])
        except AIError as exc:
            result.update(status="unavailable", error_code=exc.code, missing=[str(exc)])
        return redacted(result)

    def snapshot(self, user_id, names, args):
        if not isinstance(names, list) or not names or len(names) > len(TOOLS) or len(set(names)) != len(names):
            raise ValueError("Select unique business sources.")
        return {"period": period(**args), "captured_at": now().isoformat(),
                "sources": {name: self.call(user_id, name, args) for name in names}}

    def _sales(self, p):
        rows = self.rows("""SELECT shopify_order_id,order_name,total_price,currency,financial_status,cancelled_at,
            processed_at,created_at,synced_at,
            CASE WHEN raw_json->>'test'='true' THEN true ELSE false END AS test_order,
            COALESCE(raw_json->'shipping_address'->>'country_code',raw_json->'shipping_address'->>'countryCodeV2',
                     raw_json->>'shipping_country_code',raw_json->>'shipping_country') AS market
            FROM shopify_orders WHERE COALESCE(processed_at,created_at)>=%s::timestamptz
            AND COALESCE(processed_at,created_at)<%s::timestamptz
            ORDER BY COALESCE(processed_at,created_at),shopify_order_id LIMIT 10001""", (p["start_utc"], p["end_utc"]))
        metrics = sales_metrics(rows)
        return {"metrics": metrics, "freshness": freshness(rows), "row_count": len(rows),
                "records": [{"id": r["shopify_order_id"], "label": r.get("order_name"), "link": TOOLS["sales"]["link"]} for r in rows[:25]],
                "missing": metrics['missing'] + (["Ledger coverage is not verified; empty results are not proof of zero store sales."] if not rows else [])}

    def _advertising(self, p):
        rows = self.rows("""SELECT i.date,i.account_id,a.currency,a.timezone_name,i.campaign_id,i.campaign_name,
            i.ad_id,i.ad_name,i.spend,i.purchases,i.purchase_value,i.impressions,i.clicks,i.synced_at
            FROM meta_ad_insights_daily i LEFT JOIN meta_ad_accounts a ON a.account_id=i.account_id
            WHERE i.date BETWEEN %s::date AND %s::date AND COALESCE(i.country,'')='' AND COALESCE(i.placement,'')=''
            ORDER BY i.date,i.ad_id LIMIT 10001""", (p["start"], p["end"]))
        return {"metrics": advertising_metrics(rows), "freshness": freshness(rows), "row_count": len(rows),
                "missing": ["No stored base-grain Meta rows for these dates. Use Ads Intelligence → Sync Performance for a completed-day refresh."] if not rows else []}

    def _products(self, p):
        rows = self.rows("""SELECT l.shopify_product_id,l.product_title,SUM(l.quantity) AS ordered_units,
            COUNT(DISTINCT o.shopify_order_id) AS orders,MAX(l.synced_at) AS synced_at
            FROM shopify_order_lines l JOIN shopify_orders o USING(shopify_order_id)
            WHERE COALESCE(o.processed_at,o.created_at)>=%s::timestamptz AND COALESCE(o.processed_at,o.created_at)<%s::timestamptz
            AND o.cancelled_at IS NULL AND lower(o.financial_status) IN ('paid','partially_paid','partially_refunded','refunded')
            AND COALESCE(o.raw_json->>'test','false')!='true'
            GROUP BY l.shopify_product_id,l.product_title ORDER BY SUM(l.quantity) DESC,l.shopify_product_id LIMIT 10001""",
            (p["start_utc"], p["end_utc"]))
        editions = self.rows("""SELECT shopify_product_id,product_title,edition_total,next_edition_number,edition_status,updated_at
            FROM edition_products ORDER BY shopify_product_id LIMIT 10001""")
        return {"ordered_products": rows[:50], "current_editions": editions[:50], "freshness": freshness(rows),
                "row_count": len(rows), "product_limit": 50, "edition_count": len(editions),
                "missing": ["Product units are ordered units, not net of returns. Product net revenue is unavailable.",
                            "Edition status is a current snapshot; cursor position is not proof of units sold."]}

    def _crm(self, p):
        rows = self.rows("""SELECT id,support_status,assigned_user_id,needs_approval,updated_at
            FROM customer_support_threads WHERE support_status IN ('Needs Reply','Waiting on Sports Cave')
            ORDER BY updated_at,id LIMIT 10001""")
        return {"followups": rows[:100], "open_followup_count": len(rows), "freshness": freshness(rows, "updated_at"),
                "row_count": len(rows), "followup_limit": 100, "as_of": now().isoformat(),
                "missing": ["Support workflow metadata only; message text, customer notes and contacts are omitted.",
                            "A sales-deal pipeline is not implemented in the existing CRM."]}

    def _operations(self, p):
        rows = self.rows("""SELECT id,shopify_order_id,assignment_status,updated_at
            FROM shopify_order_lines WHERE COALESCE(assignment_status,'') NOT IN ('Assigned','assigned','Allocated','allocated')
            ORDER BY updated_at,id LIMIT 10001""")
        return {"exceptions": rows[:100], "row_count": len(rows), "freshness": freshness(rows, "updated_at"),
                "missing": ["These are allocation status exceptions, not a complete operational health inventory."]}

    def _crm_activity(self, p):
        sends = self.rows("""SELECT status,COUNT(*) AS count,MAX(updated_at) AS updated_at
            FROM crm_marketing_sends WHERE created_at>=%s::timestamptz AND created_at<%s::timestamptz
            AND NOT test_send GROUP BY status ORDER BY status LIMIT 10001""", (p['start_utc'],p['end_utc']))
        events = self.rows("""SELECT event_type,COUNT(*) AS count,MAX(occurred_at) AS occurred_at
            FROM crm_marketing_events WHERE occurred_at>=%s::timestamptz AND occurred_at<%s::timestamptz
            GROUP BY event_type ORDER BY event_type LIMIT 10001""", (p['start_utc'],p['end_utc']))
        return {'delivery_status': sends, 'customer_event_counts': events, 'freshness': freshness(sends,'updated_at'),
                'missing': ['Event counts are not unique customer counts. No customer identities or message content are included.']}

    def _integrations(self, p):
        rows = self.rows("""SELECT id,source,status,started_at,finished_at,rows_fetched,rows_upserted,
            context->>'account_id' AS account_id FROM ads_sync_logs
            WHERE started_at>=%s::timestamptz AND started_at<%s::timestamptz
            ORDER BY started_at DESC,id DESC LIMIT 10001""", (p["start_utc"], p["end_utc"]))
        return {"syncs": rows[:100], "row_count": len(rows), "freshness": freshness(rows, "finished_at"),
                "missing": ["Only sources represented in ads_sync_logs are included; no inferred connectivity checks."]}
