"""Controlled internal actions. External provider writes deliberately have no handler."""
from .common import AIError, digest, dumps, now, text, identifier
from .security import Access
from .store import Store

CATALOGUE = {
    "create_followup_task": {"name": "Create internal CRM follow-up task", "route": "Email", "classification": "internal-write",
        "purpose": "Create a deduplicated task in the existing Home task store.", "fields": {"title": "text <= 240", "support_thread_id": "optional UUID"},
        "rollback": None, "preconditions": "Active Email and Home access; linked support thread still needs follow-up."},
    "update_support_status": {"name": "Update CRM support status", "route": "Email", "classification": "internal-write",
        "purpose": "Update existing support metadata without sending email.", "fields": {"support_thread_id": "UUID", "status": "Needs Reply | Waiting on Customer | Waiting on Sports Cave | Resolved"},
        "rollback": None, "preconditions": "Thread exists; status and update timestamp still match the approved preview."},
    "message_draft": {"name": "Prepare customer-message draft", "route": "Email", "classification": "draft",
        "purpose": "Save a reviewable text draft in the AI workspace; never submit to email transport.", "fields": {"title": "text <= 240", "body": "text <= 8000"},
        "rollback": None, "preconditions": "Active Email access."},
    "advertising_draft": {"name": "Prepare advertising draft", "route": "Ads", "classification": "draft",
        "purpose": "Save review copy in the AI workspace; manual transfer to the existing Ads editor.", "fields": {"title": "text <= 240", "body": "text <= 8000"},
        "rollback": None, "preconditions": "Active Ads access."},
    "internal_alert": {"name": "Create internal alert", "route": "Worker Health", "classification": "internal-write",
        "purpose": "Save a deduplicated alert in Automations → Activity.", "fields": {"title": "text <= 240", "body": "text <= 2000"},
        "rollback": None, "preconditions": "Administrator access."},
}
UNAVAILABLE = {
    "campaign_status": "Existing Meta posting supports specific paused-ad creation flows; no reviewed general campaign-status handler was found.",
    "advertising_budget": "No existing bounded, verified campaign-budget update service was found.",
    "send_customer_message": "Live transport exists, but is not exposed to AI until provider idempotency, exact-content approval and reconciliation are validated.",
    "publish_advertisement": "Live posting exists but requires its existing editor/review workflow; no AI publishing policy is enabled.",
    "edition_or_product_mutation": "Edition allocation, inventory and product publication remain in their established reviewed workflows.",
}
MODES = ("advice", "drafts", "approval", "automatic")

def validate(name, values):
    if name not in CATALOGUE or not isinstance(values, dict) or set(values) - set(CATALOGUE[name]["fields"]):
        raise ValueError("Unknown action or input fields.")
    values = dict(values)
    if name in {"message_draft", "advertising_draft", "internal_alert"}:
        values = {"title": text(values.get("title"), 240), "body": text(values.get("body"), 8000 if name != "internal_alert" else 2000)}
    elif name == "create_followup_task":
        values["title"] = text(values.get("title"), 240)
        if values.get("support_thread_id"):
            values["support_thread_id"] = identifier(values["support_thread_id"])
        else:
            values.pop("support_thread_id", None)
    else:
        values["support_thread_id"] = identifier(values.get("support_thread_id"))
        if values.get("status") not in {"Needs Reply", "Waiting on Customer", "Waiting on Sports Cave", "Resolved"}:
            raise ValueError("Invalid support status.")
    return values

class Actions:
    def __init__(self, store=None, access=None):
        self.store, self.access = store or Store(), access or Access()

    def before(self, conn, name, values):
        if values.get("support_thread_id"):
            row = conn.execute("SELECT id,support_status,needs_approval,updated_at FROM customer_support_threads WHERE id=%s FOR UPDATE",
                               (values["support_thread_id"],)).fetchone()
            if not row:
                raise ValueError("Support thread no longer exists.")
            if name == "create_followup_task" and row["support_status"] not in {"Needs Reply", "Waiting on Sports Cave"}:
                raise ValueError("Support thread no longer needs follow-up.")
            return {k: str(v) if k in {"id", "updated_at"} else v for k, v in row.items()}
        return {}

    def require(self, owner, name):
        user = self.access.require(owner, "AI Assistant")
        self.access.require(owner, CATALOGUE[name]["route"], admin=name == "internal_alert")
        if name == "create_followup_task":
            self.access.require(owner, "Dashboard")
        return user

    def propose(self, owner, name, values, *, mode="approval", key=None):
        values = validate(name, values)
        self.require(owner, name)
        if mode not in MODES:
            raise ValueError("Invalid execution mode.")
        if mode == "drafts" and CATALOGUE[name]["classification"] != "draft":
            raise ValueError("Prepare drafts mode can only save draft actions.")
        with self.store.db() as conn:
            before = self.before(conn, name, values)
            proposed = {"action": name, "inputs": values, "before": before, "mode": mode,
                        "classification": CATALOGUE[name]["classification"], "status": "proposed", "approved_hash": None,
                        "proposed_at": now().isoformat()}
            proposed["parameters_hash"] = digest({k: proposed[k] for k in ("action", "inputs", "before", "mode")})
            row = self.store.insert(conn, "action", owner, proposed, key=key)
            if row["body"]["parameters_hash"] != proposed["parameters_hash"]:
                raise AIError("dedup_conflict", "This duplicate key already covers different action parameters.")
            return row

    def approve(self, owner, action_id, parameters_hash):
        with self.store.db() as conn:
            row = self.store.get("action", action_id, owner, conn=conn, for_update=True)
            body = dict(row["body"])
            self.require(owner, body["action"])
            if body["mode"] != "approval" or body["status"] != "proposed" or parameters_hash != body["parameters_hash"]:
                raise ValueError("Approval must cover this exact pending action.")
            if self.before(conn, body["action"], body["inputs"]) != body["before"]:
                raise AIError("stale_approval", "The source state changed. Prepare and approve a new preview.")
            body.update(status="approved", approved_hash=parameters_hash, approved_by=str(owner), approved_at=now().isoformat())
            return self.store.update(conn, row, body)

    def execute(self, owner, action_id, *, policy=None, dry_run=False):
        try:
            return self._execute(owner, action_id, policy=policy, dry_run=dry_run)
        except (AIError, ValueError, PermissionError) as exc:
            code = exc.code if isinstance(exc, AIError) else 'permission_denied' if isinstance(exc, PermissionError) else 'invalid_action'
            if not dry_run:
                try:
                    with self.store.db() as conn:
                        row = self.store.get('action', action_id, owner, conn=conn, for_update=True)
                        if code == 'stale_approval':
                            body = {**row['body'], 'status': 'invalidated', 'approved_hash': None, 'error_code': code}
                            self.store.update(conn, row, body)
                        self.store.insert(conn, 'audit', owner, {'event': 'action_failed',
                            'action_id': str(row['id']), 'error_code': code, 'attempted_at': now().isoformat()})
                except (AIError, PermissionError):
                    # The original failure remains visible even if audit storage is down.
                    pass
            raise

    def _execute(self, owner, action_id, *, policy=None, dry_run=False):
        with self.store.db() as conn:
            row = self.store.get("action", action_id, owner, conn=conn, for_update=True)
            body = dict(row["body"])
            name, values = body["action"], validate(body["action"], body["inputs"])
            self.require(owner, name)
            if body["status"] == "completed":
                return row
            if body['status'] == 'invalidated':
                raise AIError('stale_approval', 'Prepare a new action preview; this approval was invalidated.')
            if self.before(conn, name, values) != body["before"]:
                raise AIError("stale_approval", "Source state changed; the approval is no longer valid.")
            if dry_run:
                return {"preview": body, "dry_run": True}
            if body["mode"] == "advice":
                raise PermissionError("Advice-only actions cannot execute.")
            if body["mode"] == "approval" and body.get("approved_hash") != body["parameters_hash"]:
                raise PermissionError("Approve the exact action parameters first.")
            if body["mode"] == "automatic":
                self._policy(conn, owner, name, policy)
            if body["mode"] == "drafts" and CATALOGUE[name]["classification"] != "draft":
                raise PermissionError("This mode only prepares drafts.")
            # All supported writes are in this same DB transaction; a crash cannot
            # leave a task created with an unrecorded successful action.
            if name == "create_followup_task":
                from dashboard_task_write import create_in_transaction
                from sports_cave_dashboard import CRM_FOLLOWUP_TASK_GROUP
                metadata = {"ai_action_id": str(row["id"]), "support_thread_id": values.get("support_thread_id")}
                result = create_in_transaction(conn, values['title'], CRM_FOLLOWUP_TASK_GROUP, metadata=metadata, actor=str(owner))
                verified = conn.execute("SELECT id,title,status FROM dashboard_tasks WHERE id=%s", (result["id"],)).fetchone()
                link = "?page=Dashboard"
            elif name == "update_support_status":
                result = conn.execute("""UPDATE customer_support_threads SET support_status=%s,last_handled_by=%s,
                    last_handled_at=now(),updated_at=now() WHERE id=%s RETURNING id,support_status,updated_at""",
                    (values["status"], str(owner), values["support_thread_id"])).fetchone()
                verified = conn.execute("SELECT id,support_status,updated_at FROM customer_support_threads WHERE id=%s",
                                        (result["id"],)).fetchone()
                link = "?page=Email"
            else:
                result = self.store.insert(conn, "alert" if name == "internal_alert" else "draft", owner,
                    {"action": name, **values, "source_action": str(row["id"]), "status": "unread" if name == "internal_alert" else "draft"},
                    key=str(row["id"]))
                verified = self.store.get("alert" if name == "internal_alert" else "draft", result["id"], owner, conn=conn)
                link = "?page=AI%20Automations"
            if not verified or (name == 'create_followup_task' and verified['title'] != values['title']) or (
                    name == 'update_support_status' and verified['support_status'] != values['status']) or (
                    name in {'message_draft', 'advertising_draft', 'internal_alert'} and
                    any(verified['body'].get(key) != value for key, value in values.items())):
                raise AIError("verification_failed", "The internal action did not verify; the transaction was rolled back.")
            body.update(status="completed", executed_at=now().isoformat(),
                        policy=policy, result={"id": str(result["id"]), "link": link, "verified": True},
                        after={k: str(v) for k, v in verified.items() if k in {"id", "status", "support_status", "title", "updated_at"}})
            self.store.insert(conn, "audit", owner, {"event": "action_executed", "action_id": str(row["id"]), **body})
            return self.store.update(conn, row, body)

    def _policy(self, conn, owner, name, policy):
        if not isinstance(policy, dict) or set(policy) != {"automation_id", "version"}:
            raise PermissionError("An explicit bounded automation policy is required.")
        row = self.store.get("automation", policy["automation_id"], owner, conn=conn, for_update=True)
        cfg = row["body"]
        if row["version"] != policy["version"] or not cfg["enabled"] or cfg["dry_run"] or name not in cfg["allowed_actions"]:
            raise PermissionError("The automation policy changed or does not authorise this action.")
        if name not in {"create_followup_task", "internal_alert"}:
            raise PermissionError("Automatic execution is limited to internal tasks and alerts.")
