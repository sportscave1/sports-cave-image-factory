"""Versioned daily brief. Numerical evidence is persisted before optional AI work."""
from datetime import date, timedelta
from .common import AIError, now, period, redacted
from .data import BusinessTools, TOOLS, number, ratio, compact_evidence
from .assistant import INSTRUCTIONS
from .security import Access
from .service import Service, response_text
from .store import Store

def comparisons(current, previous, last_week):
    results = []
    specs = [('sales', 'by_currency', ('currency',), ('orders', 'order_total_revenue', 'aov')),
             ('advertising', 'by_account', ('account_id', 'currency', 'timezone_name'),
              ('spend', 'purchases', 'attributed_revenue', 'cpa', 'attributed_roas'))]
    for source, group, dimensions, metrics in specs:
        def index(snapshot):
            rows = snapshot.get('sources', {}).get(source, {}).get('metrics', {}).get(group, [])
            return {tuple(r.get(d) for d in dimensions): r for r in rows}
        base, prior, week = map(index, (current, previous, last_week))
        for key, values in base.items():
            for metric in metrics:
                value = number(values.get(metric))
                row = {'source': source, **dict(zip(dimensions, key)), 'metric': metric, 'current': value}
                for label, other in (("preceding_day", prior), ("same_weekday_last_week", week)):
                    old = number(other.get(key, {}).get(metric))
                    row[label] = old
                    comparison_snapshot = previous if label == 'preceding_day' else last_week
                    incomplete = source == 'sales' and any(
                        snap.get('sources', {}).get('sales', {}).get('metrics', {}).get('financial_coverage_incomplete')
                        for snap in (current, comparison_snapshot))
                    row[label + "_change_percent"] = ratio((value - old) * 100, old) if value is not None and old is not None and not incomplete else None
                    if incomplete:
                        row[label + '_limitation'] = 'Incomplete financial coverage; currency groups may contain a changing subset of orders.'
                results.append(row)
    return results

class Briefs:
    def __init__(self, store=None, access=None, tools=None, ai=None):
        self.store, self.access = store or Store(), access or Access()
        self.tools, self.ai = tools or BusinessTools(self.store, self.access), ai or Service(self.store)

    def read(self, owner, report_id):
        self.access.require(owner, "AI Daily Brief")
        row = self.store.get("report", report_id, owner)
        for source in row["body"].get("sources", []):
            self.access.require(owner, TOOLS[source]["route"])
        return row

    def generate(self, owner, report_date=None, *, key, cancelled=lambda: False, previous_report_id=None):
        self.access.require(owner, "AI Daily Brief")
        day = date.fromisoformat(period(report_date, report_date)["end"])
        sources = [name for name, spec in TOOLS.items() if self.access.visible(owner, spec["route"])]
        if not sources:
            raise PermissionError("No business sources are available to this account.")
        if previous_report_id:
            self.read(owner, previous_report_id)
        # Retry returns the same version, including numerical-only results after a crash.
        with self.store.db() as conn:
            self.store.lock(conn, "brief:" + key)
            existing = conn.execute("SELECT * FROM os_ai_private.records WHERE scope='sports-cave' AND kind='report' AND dedup_key=%s AND owner_id=%s",
                                    (key, str(owner))).fetchone()
            if existing:
                return existing
        snapshots = {}
        for offset in sorted(set([0, 1, 7] + list(range(7)))):
            if cancelled():
                raise AIError("cancelled", "Report cancelled before the next source collection.")
            selected = (day - timedelta(days=offset)).isoformat()
            snapshots[str(offset)] = self.tools.snapshot(owner, sources, {"start": selected, "end": selected})
        body = {"period": snapshots["0"]["period"], "generated_at": now().isoformat(), "sources": sources,
                "snapshot": snapshots["0"], "preceding_day": snapshots["1"], "same_weekday_last_week": snapshots["7"],
                "seven_day_trend": [{"date": snapshots[str(i)]["period"]["start"],
                    "sales": snapshots[str(i)]["sources"].get("sales", {}).get("metrics"),
                    "advertising": snapshots[str(i)]["sources"].get("advertising", {}).get("metrics", {}).get("by_account")}
                    for i in range(6, -1, -1)],
                "comparisons": comparisons(snapshots["0"], snapshots["1"], snapshots["7"]),
                "commentary": "", "commentary_status": "unavailable", "commentary_error": "not_generated",
                "previous_report_id": previous_report_id,
                "missing": ["Access not granted: " + name for name in TOOLS if name not in sources]}
        row = self.store.create("report", owner, body, key=key)
        # A competing generator that won the unique key owns this version.
        if row["body"]["generated_at"] != body["generated_at"]:
            return row
        try:
            context = {k: v for k, v in body.items() if k not in {"preceding_day", "same_weekday_last_week"}}
            payload = self.ai.generate("brief", INSTRUCTIONS + " Produce a daily business brief. Include three prioritised recommendations if evidence supports them; otherwise explain insufficient evidence.",
                                       redacted(compact_evidence(context)), owner=owner, cancelled=cancelled)
            body.update(commentary=response_text(payload), commentary_status="available", commentary_error="")
        except AIError as exc:
            body.update(commentary_status="unavailable", commentary_error=exc.code)
        self.read(owner, row["id"])
        with self.store.db() as conn:
            row = self.store.update(conn, row, body)
        return row
