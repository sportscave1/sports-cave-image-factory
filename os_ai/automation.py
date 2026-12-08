"""Versioned, deterministic workflow policies. Every seed starts disabled and dry."""
from datetime import datetime, timedelta, time
from decimal import Decimal
from .actions import Actions
from .common import AIError, SCOPE, SYDNEY, digest, now, period, text
from .data import BusinessTools, number
from .jobs import Jobs
from .security import Access
from .store import Store

WORKFLOWS = {
    "daily_brief": {"label": "Daily business brief", "actions": [], "trigger": "schedule"},
    "stale_followups": {"label": "Stale CRM follow-ups", "actions": ["create_followup_task"], "trigger": "schedule"},
    "advertising_anomaly": {"label": "Advertising anomaly alert", "actions": ["internal_alert"], "trigger": "schedule"},
    "sync_failure": {"label": "Data-sync failure alert", "actions": ["internal_alert"], "trigger": "event"},
}

def seed(kind):
    spec = WORKFLOWS[kind]
    return {"kind": kind, "enabled": False, "dry_run": True, "time": "08:00",
            "timezone": "Australia/Sydney", "trigger": spec["trigger"], "allowed_actions": [],
            "max_actions_per_run": 10, "followup_days": None, "account_id": "", "currency": "",
            "anomaly_metric": "spend", "threshold": None, "minimum_purchases": None}

def validate_config(cfg):
    if not isinstance(cfg, dict) or cfg.get("kind") not in WORKFLOWS or set(cfg) != set(seed(cfg["kind"])):
        raise ValueError("Invalid workflow configuration.")
    kind = cfg["kind"]
    for key in ("enabled", "dry_run"):
        if type(cfg[key]) is not bool:
            raise ValueError("Workflow switches must be booleans.")
    time.fromisoformat(cfg["time"])
    if len(cfg["time"]) != 5 or cfg["timezone"] != "Australia/Sydney" or cfg["trigger"] != WORKFLOWS[kind]["trigger"]:
        raise ValueError("Use HH:MM in Australia/Sydney and this workflow's supported trigger.")
    if type(cfg["max_actions_per_run"]) is not int or not 1 <= cfg["max_actions_per_run"] <= 100:
        raise ValueError("Choose a per-run action limit between 1 and 100.")
    if not isinstance(cfg["allowed_actions"], list) or set(cfg["allowed_actions"]) - set(WORKFLOWS[kind]["actions"]):
        raise ValueError("This workflow can only perform its listed internal actions.")
    if cfg["enabled"] and not cfg["dry_run"] and cfg["allowed_actions"] != WORKFLOWS[kind]["actions"]:
        raise ValueError("Authorise this workflow's exact internal action policy before enabling live internal execution.")
    if cfg["followup_days"] is not None and (type(cfg["followup_days"]) is not int or not 1 <= cfg["followup_days"] <= 365):
        raise ValueError("Follow-up interval must be 1–365 days.")
    if cfg["enabled"] and kind == "stale_followups" and cfg["followup_days"] is None:
        raise ValueError("Configure your follow-up interval before enabling this workflow.")
    if kind == "advertising_anomaly":
        if cfg["anomaly_metric"] not in {"spend", "cpa", "attributed_roas"}:
            raise ValueError("Choose spend, CPA or attributed ROAS.")
        if cfg["enabled"]:
            if not cfg["account_id"] or not cfg["currency"] or number(cfg["threshold"]) is None or number(cfg["threshold"]) <= 0:
                raise ValueError("Configure an ad account, currency and positive threshold.")
            if type(cfg["minimum_purchases"]) is not int or cfg["minimum_purchases"] < 0:
                raise ValueError("Configure a minimum purchase sample size (zero is allowed).")
    return cfg

def due(cfg, at):
    local = at.astimezone(SYDNEY)
    return cfg["enabled"] and cfg["trigger"] == "schedule" and local.time().replace(tzinfo=None) >= time.fromisoformat(cfg["time"])

class Automations:
    def __init__(self, store=None, access=None, tools=None):
        self.store, self.access = store or Store(), access or Access()
        self.tools = tools or BusinessTools(self.store, self.access)
        self.actions = Actions(self.store, self.access)
        self.jobs = Jobs(self.store)

    def initialise(self, owner):
        self.access.require(owner, "AI Automations", admin=True)
        return [self.store.create("automation", owner, seed(kind), key=str(owner) + ":" + kind) for kind in WORKFLOWS]

    def save(self, owner, automation_id, version, cfg):
        self.access.require(owner, "AI Automations", admin=True)
        validate_config(cfg)
        with self.store.db() as conn:
            row = self.store.get("automation", automation_id, owner, conn=conn, for_update=True)
            if row["version"] != version or cfg["kind"] != row["body"]["kind"]:
                raise AIError("conflict", "Reload the workflow before saving this version.")
            self.store.insert(conn, "automation_version", owner,
                {"automation_id": str(row["id"]), "version": row["version"], "config": row["body"]})
            updated = self.store.update(conn, row, cfg)
            self.store.insert(conn, "audit", owner, {"event": "workflow_configured", "automation_id": str(row["id"]),
                                                   "version": updated["version"], "config": cfg})
            return updated

    def schedule(self, at=None):
        at = at or now()
        with self.store.db() as conn:
            configs = conn.execute("""SELECT * FROM os_ai_private.records WHERE scope=%s AND kind='automation'
                AND body->>'enabled'='true' ORDER BY id LIMIT 1001""", (SCOPE,)).fetchall()
        if len(configs) > 1000:
            raise AIError("workflow_limit", "More than 1000 enabled workflows; scheduler requires reviewed pagination.")
        for row in configs:
            owner, cfg = row["owner_id"], row["body"]
            try:
                self.access.require(owner, "AI Automations", admin=True)
                validate_config(cfg)
                if cfg["trigger"] == "event":
                    self._events(row)
                elif due(cfg, at):
                    day = at.astimezone(SYDNEY).date().isoformat()
                    payload = {"automation_id": str(row["id"]), "version": row["version"], "local_date": day}
                    self.jobs.enqueue(owner, "automation", payload,
                        f"schedule:{row['id']}:{day}", concurrency_key="automation:" + str(row["id"]))
            except (PermissionError, ValueError):
                # Keep the config for review, but make blocked owners visible.
                self.store.create("alert", owner, {"title": "Workflow requires attention",
                    "body": "Owner permissions or configuration are no longer valid.", "automation_id": str(row["id"])},
                    key=f"invalid:{row['id']}:{row['version']}")
            except AIError as exc:
                if exc.code != 'queue_full':
                    raise

    def _events(self, row):
        self.access.require(row["owner_id"], "Worker Health", admin=True)
        with self.store.db() as conn:
            events = conn.execute("""SELECT e.id,e.source,e.status,e.finished_at FROM ads_sync_logs e
                WHERE e.status IN ('failed','error') AND COALESCE(e.finished_at,e.started_at)>=%s::timestamptz
                AND NOT EXISTS(SELECT 1 FROM os_ai_private.jobs j WHERE j.scope=%s AND j.owner_id=%s
                    AND j.kind='automation' AND j.dedup_key=%s || e.id::text)
                ORDER BY e.started_at,e.id LIMIT 100""", (row['updated_at'],SCOPE,str(row['owner_id']),
                    str(row['owner_id']) + f":event:{row['id']}:{row['version']}:")).fetchall()
        for event in events:
            payload = {"automation_id": str(row["id"]), "version": row["version"],
                       "event_id": str(event["id"]), "event_source": str(event["source"])}
            self.jobs.enqueue(row["owner_id"], "automation", payload,
                f"event:{row['id']}:{row['version']}:{event['id']}", concurrency_key="automation:" + str(row["id"]))

    def run(self, owner, payload, *, job_id, cancelled=lambda: False, force_dry=False):
        self.access.require(owner, "AI Automations", admin=True)
        row = self.store.get("automation", payload["automation_id"], owner)
        cfg = validate_config(row["body"])
        if row["version"] != payload["version"] or (not cfg["enabled"] and not force_dry):
            raise AIError("policy_changed", "The workflow is disabled or its version changed.")
        dry = cfg["dry_run"] or force_dry
        policy = {"automation_id": str(row["id"]), "version": row["version"]}
        kind, proposals, missing = cfg["kind"], [], []
        if kind == "daily_brief":
            from .brief import Briefs
            day = (datetime.fromisoformat(payload.get("local_date") or now().astimezone(SYDNEY).date().isoformat()).date() - timedelta(days=1)).isoformat()
            if dry:
                return {"dry_run": True, "would_generate": period(day, day), "ai_request_made": False}
            report = Briefs(self.store, self.access, self.tools).generate(owner, day,
                key="scheduled:" + str(row["id"]) + ":" + str(row["version"]) + ":" + day, cancelled=cancelled)
            return {"report_id": str(report["id"]), "commentary_status": report["body"]["commentary_status"]}
        if kind == "stale_followups":
            if cfg["followup_days"] is None:
                raise ValueError("Configure a follow-up interval before running.")
            source = self.tools.call(owner, "crm", {})
            if source["status"] != "available":
                raise AIError("source_unavailable", "CRM follow-ups are unavailable.")
            cutoff = now() - timedelta(days=cfg["followup_days"])
            for item in source["followups"]:
                updated = datetime.fromisoformat(str(item["updated_at"]).replace("Z", "+00:00"))
                if updated < cutoff:
                    proposals.append(("create_followup_task", {"title": "Review stale CRM support follow-up",
                        "support_thread_id": str(item["id"])}, "followup:" + str(item["id"]) + ":" + str(item["updated_at"])))
            if source["open_followup_count"] > len(source["followups"]):
                missing.append("Only the 100 oldest support follow-ups were considered.")
        elif kind == "advertising_anomaly":
            if not cfg["account_id"] or number(cfg["threshold"]) is None or cfg["minimum_purchases"] is None:
                raise ValueError("Configure the account, currency, threshold and sample size before running.")
            source = self.tools.call(owner, "advertising", {})
            if source["status"] != "available":
                raise AIError("source_unavailable", "Advertising evidence is unavailable.")
            for item in source["metrics"]["by_account"]:
                if item["account_id"] != cfg["account_id"] or item["currency"] != cfg["currency"]:
                    continue
                value = number(item.get(cfg["anomaly_metric"]))
                purchases = number(item.get("purchases"))
                threshold = number(cfg["threshold"])
                if value is None or purchases is None or purchases < cfg["minimum_purchases"]:
                    missing.append("Account metrics or configured purchase sample are insufficient.")
                    continue
                anomaly = value < threshold if cfg["anomaly_metric"] == "attributed_roas" else value > threshold
                if anomaly:
                    evidence = f"{cfg['anomaly_metric']}={value}; configured threshold={threshold}; purchases={purchases}; currency={cfg['currency']}; period={source['period']['start']}; account timezone={item['timezone_name']}. Review Meta Review before taking action; no spend change performed."
                    proposals.append(("internal_alert", {"title": "Advertising metric crossed your configured threshold", "body": evidence},
                                      f"ad:{cfg['account_id']}:{source['period']['start']}:{cfg['anomaly_metric']}"))
            if not source["metrics"]["by_account"]:
                missing.append("No stored advertising data.")
            elif not any(item['account_id'] == cfg['account_id'] and item['currency'] == cfg['currency']
                         for item in source['metrics']['by_account']):
                missing.append('No stored data matches the configured account and currency.')
        elif kind == "sync_failure":
            if not payload.get("event_id"):
                raise ValueError("This workflow requires an observed sync-failure event.")
            with self.store.db() as conn:
                event = conn.execute("SELECT id,source,status FROM ads_sync_logs WHERE id=%s", (int(payload["event_id"]),)).fetchone()
            if not event or event["status"] not in {"failed", "error"}:
                return {"skipped": "Source sync is no longer failed."}
            proposals.append(("internal_alert", {"title": "Data sync failed", "body": f"Saved sync {event['id']} ({event['source']}) is {event['status']}. Review Worker Health and the source sync page."}, "sync:" + str(event["id"])))
        results = []
        for name, values, identity in proposals[:cfg["max_actions_per_run"]]:
            if cancelled():
                raise AIError("cancelled", "Cancelled between automation steps.")
            current = self.store.get("automation", row["id"], owner)
            if current["version"] != row["version"]:
                raise AIError("policy_changed", "Workflow policy changed during execution.")
            self.access.require(owner, "AI Automations", admin=True)
            if dry:
                results.append({"would_run": name, "inputs": values})
                continue
            action = self.actions.propose(owner, name, values, mode="automatic",
                key=f"automation:{row['id']}:{digest(identity)}")
            results.append(self.actions.execute(owner, action["id"], policy=policy)["body"]["result"])
        return {"dry_run": dry, "steps": results, "matched": len(proposals),
                "limited": len(proposals) > cfg["max_actions_per_run"], "missing": missing, "policy": policy}
