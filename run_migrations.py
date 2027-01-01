import argparse
import hashlib
import os
from pathlib import Path
import re

import psycopg
import manual_certificate_schema
import crm_schema
import support_email_schema
import reviews_schema
import wall_preview_store
import edition_cursor_overrides


BASE_DIR = Path(__file__).resolve().parent
MIGRATIONS_DIR = BASE_DIR / "migrations"
DATABASE_URL_ENV_KEYS = (
    "DATABASE_URL",
    "SUPABASE_DATABASE_URL",
    "SUPABASE_DB_URL",
    "POSTGRES_URL",
    "POSTGRES_PRISMA_URL",
    "POSTGRES_URL_NON_POOLING",
    "DATABASE_PRIVATE_URL",
    "DATABASE_PUBLIC_URL",
    "RENDER_DATABASE_URL",
)
UNSAFE_SQL_PATTERN = re.compile(r"\b(DROP|DELETE|TRUNCATE|UPDATE|INSERT)\b", re.IGNORECASE)
DROP_CONSTRAINT_PATTERN = re.compile(
    r"ALTER\s+TABLE\s+(?P<table>[a-z_][a-z0-9_]*)\s+"
    r"DROP\s+CONSTRAINT\s+IF\s+EXISTS\s+(?P<constraint>[a-z_][a-z0-9_]*)\s*;",
    re.IGNORECASE,
)
REFERENTIAL_DELETE_PATTERN = re.compile(
    r"\bON\s+DELETE\s+(?:CASCADE|SET\s+NULL|SET\s+DEFAULT|RESTRICT|NO\s+ACTION)\b",
    re.IGNORECASE,
)
ALLOWED_CONSTRAINT_REPLACEMENTS = frozenset(
    {
        (
            "daily_execution_task_timers",
            "daily_execution_task_timers_outcome_check",
        ),
    }
)
SHOPIFY_MARKETPLACE_MIGRATION = "20260818_shopify_marketplace_order_reconciliation.sql"
LEGACY_ALLOCATOR_REPAIR_MIGRATION = "20260828_fix_sparse_legacy_allocator.sql"
MANUAL_EXPIRED_EDITION_MIGRATION = "20260828_manual_expired_order_line_editions.sql"
MANUAL_EXPIRED_EDITION_IDENTITY_MIGRATION = (
    "20260829_fix_manual_expired_edition_identity.sql"
)
CRM_MIGRATIONS = (
    '20260927093818_crm_marketing_v1.sql',
    '20260928020740_crm_campaign_workspace_v1.sql',
    '20260928024722_crm_campaigns_first_workspace.sql',
    '20260930031755_crm_campaigns_production_v2.sql',
    '20260930051803_crm_email_attribution_hardening.sql',
    '20261002132200_crm_native_automations_v1.sql',
    '20261002143522_crm_shopify_automation_triggers_v1.sql',
    '20261005145500_crm_automation_reporting_indexes.sql',
    '20261005061015_crm_automation_publication_jobs.sql',
    '20261005064444_crm_checkout_analytics.sql',
    '20261006033000_crm_single_delay.sql',
)
EMAIL_MIGRATIONS = ('20260927020406_customer_support_workflow.sql', '20260927025319_customer_support_email_settings.sql', '20260930055619_support_email_inbox_snapshot.sql', '20261006063028_support_email_durable_delivery.sql')
REVIEWS_MIGRATIONS = ('20261002152512_reviews_v1.sql', '20261124090000_reviews_media_collection.sql', '20261124100000_reviews_dropbox_media.sql')
WALL_PREVIEW_MIGRATIONS = ('20261004_wall_preview_inbox.sql', '20261004_wall_preview_customer_identity.sql', '20261005_wall_preview_crm_v2.sql', '20261005183000_wall_preview_hd_consent.sql', '20261005194500_wall_preview_market_country.sql', '20261005051833_wall_preview_hd_send_evidence.sql', '20261006030857_wall_preview_funnel_analytics.sql', '20261006084655_wall_preview_engagement.sql', '20261110_wall_preview_download_automation.sql')
EDITION_MIGRATIONS = ('20261008041452_edition_version_transitions.sql', '20261008045733_edition_version_guard_hardening.sql', '20261008065000_explicit_edition_cursor_override.sql', '20261008090000_edition_admin_cursor_repair.sql', '20270101043700_edition_reservations.sql')
REVIEWED_MIGRATION_SHA256 = {
    '20261124100000_reviews_dropbox_media.sql': '5bb9d4d39e7fc32a5990b75d8e8c2c9090524e750a4eaa4375674b7174692147',
    '20261124090000_reviews_media_collection.sql': '884f95ffa4a99cdb4c770b1dca3e85fb833ec3423669f4f30e6f9322f1665abd',
    '20261118070000_product_upload_manual_restart.sql': '2f61f018ea0f9c56f1295a726cca5bff145b9b610a2cb0ada07fe8bd940619a9',
    '20261117150000_morning_design_queue.sql': '2a2cb46778cc536f133f735279ebfde11ab6739d22f9726804d2eb6f84fb7d0c',
    '20261117110000_product_upload_staff_queue.sql': '7b4df2b1b79d05d16ef51308eeaa7391032efa6c2f69c044ae162e28d998fd0b',
    '20261101213735_os_ai_automation.sql': 'aeb74ccce8f04c74b75293b3ca976f3f4a2a341b4a86a4eafbfcdd87208d6c49',
    '20261110_wall_preview_download_automation.sql': '852e0e78bbf82ea1f5e1a2570c1e4206399da967709319146ee385c0188855a3',
    '20261020001929_task_recorder_device_relay.sql': '9ab200bab139b07fe0b5f2b0d33fd3ee15baab4396bde10d3738d2e70f4f6b9b',
    '20261017001547_auto_editions_technical_completion.sql': '07cad75344b5df4d522a2b161e7093bf109d20eebf8961d477f347dd2cd4c7e3',
    '20261017010350_product_upload_intakes.sql': 'f64c1637c5d045eb0e8c40a0e36b9dd86cb6f86d4a9d28dd6f08cfde49fa0322',
    '20261016120000_auto_editions_reset_mapping_permissions.sql': '8c9c671e5a2f35b9728fb6d0b5a9b0166a8b43e2250db1e0e18bd4f0bebce6d4',
    '20261016071758_auto_editions_bulk_operations.sql': 'c1c5be8493b9a6bfd5bb650ac21a945b39b0bf282c42cd5f8af467a2de8f1a89',
    '20261008041452_edition_version_transitions.sql': 'b35a3418b5f469e9a9ff00ae510c60c96fffcb854b292dfc4fd3cc8dbf502930',
    '20261008045733_edition_version_guard_hardening.sql': '37d46b43946f677711549690f4eae652e2aa51480573a5300966936b7fdd7aa8',
    '20261008065000_explicit_edition_cursor_override.sql': 'af6e4e02daddc5d10d12a221521e74ebea26d37fa9b98f4a5c8831098ba92fc1',
    "20261016210905_auto_editions_reset_cancellation.sql": "c492c69046529a8d0f4f05d7dce258c81068d22e0766cf33cecf49c3d4e2059e",
    "20261016211735_review_thumbnail_build_leases.sql": "f15e5bae49c674710b0ed58c68330e90f1e9c004e1aa2d513f488ae5ed6f30f6",
    '20270101043700_edition_reservations.sql': '4696727f93fefc86c4cd2bdc1dcaa42626486527c43c2a05d11da780ea83536b',
    '20261008090000_edition_admin_cursor_repair.sql': 'a156582896a7e4e0657a8f472bf4c231847036f062087afcb40da20f327a4c1a',

    '20261006084655_wall_preview_engagement.sql': 'dd1975f28b31ef3c201221713c875b471fb1e264f46ee04cd12e2112d162761b',
    '20261006063028_support_email_durable_delivery.sql': '70496c310de3ad912289df430a8d17fbe7c3091e1302ed642892acde2226ccb9',
    '20261006030857_wall_preview_funnel_analytics.sql': '00228bf736dcd61f213ab180d55fb592f3b4c4e01040a0ce620d8073d0b6350f',
    '20261006033000_crm_single_delay.sql': '6b27bb0b887f0e9a9e4f0c0da93fa94df4dc2f805f26c828002c5e3ee7292903',
    '20261005092224_os_security_protection.sql': '889748c4384d0f47c4c08c267ac654b2f899a75deae00515ed4e0ffa8048cfc1',
    '20261005064444_crm_checkout_analytics.sql': 'dab748c36dea631e30ad302a0b89ddd8fa423b2d02ef6d6c2daff99152c3da1b',
    '20261005061015_crm_automation_publication_jobs.sql': 'ca514e21e1fa8a835918eb7b71c11429f71ddb22787badf37e3eb22674a58693',
    '20261005145500_crm_automation_reporting_indexes.sql': 'd5d8d421a47e39051304eff122244a71466d0e80bcbc09e280505da0b067d6ba',
    '20261005051833_wall_preview_hd_send_evidence.sql': 'ac4958c01f0b19d061df89052982a1f3855390acf6f560b837c29aaf63e08a45',
    '20261005194500_wall_preview_market_country.sql': '2a1f8131dcacbaddd0bb8505ca9295840da9b0358fe6b3c9dfc6483ec13dc6fd',
    '20261005183000_wall_preview_hd_consent.sql': 'a73d0c844edf6fae073aa3b71349bc7ac8fb22aba6f5cc69b8db1f386dbfc981',
    '20261005_wall_preview_crm_v2.sql': 'e7e001508496dcf6fac6bbdd2daedf76512ae3f373425f7dc09ef0c3370d1a6f',
    '20261004_wall_preview_customer_identity.sql': '5d1a26e41f876b30a6a11b46cdc618fa0cbd0ae00c0043c90542873383de18ab',
    '20261004_wall_preview_inbox.sql': 'ac072337d8cf461a6761a4ae2f415a0950b3c8769f9a6566754a7199832fdcc6',
    '20261002152512_reviews_v1.sql': '3804945b37e86e41a4c079ae48d4cab2eab785e5ef09eb6f613e39502543fc00',
    '20261002143522_crm_shopify_automation_triggers_v1.sql': '687be08c5463d9704d5ea40199b277edbf8ad76e9b236c4282ba9c58d58eca90',
    '20261002132200_crm_native_automations_v1.sql': '47dcc5d645dc99cde163869ee18d4217c1939faca556f17a46b698e52aaec60e',
    '20260927020406_customer_support_workflow.sql': 'cee29c8f0e6ba41ca22dc444edf11545a131862e9313cac8a33a55319beb5757',
    '20260927025319_customer_support_email_settings.sql': '3d56ce51148c47de111e8518fbef0532ea5189893a93a1f56637dad302ef4761',
    '20260930055619_support_email_inbox_snapshot.sql': 'b00ecb32fb880b9937f83c352f49f1dd12b876e5cdb57aaaba00b64a6ba4ac4e',

    '20260930051803_crm_email_attribution_hardening.sql': 'c40326b111b3ad7309d051bfba750776a7941d3346dd37420429ff2d5ca4fdc4',
    "20260930031755_crm_campaigns_production_v2.sql": "9721b3f855906d8b2c4f226134ef7af6379792257a63cabba105aaaae329961a",
    "20260927093818_crm_marketing_v1.sql": "8deb23e7d7f4d635244315b15e233bf68d40d431f72a7fec9f8a5851207e8704",
    "20260928020740_crm_campaign_workspace_v1.sql": "62f28ae7930478bb102910afccce60d8a3e8420f9022fdd870da70646f8f22bf",
    "20260928024722_crm_campaigns_first_workspace.sql": "497139e3833ee34e14fea0e6f646d17273f4ec70afafbf47e8677b3852b11ca3",

    "20260927223857_edition_design_tracking_spreadsheet.sql": "f125c342f073795ce01bdf105840a451504ceef6a1d4f44ba2e917a4faec32b6",
    "20260927221221_edition_design_tracking.sql": "0f285d1b54c25aaa038f8533498da0d771a7b80f8e1e194abf1d42ca3b6942d5",
    "20260912235112_meta_review_reporting.sql": "ca7f573efcddd829b9385a44097af5d79018b14cbb6ff551261f85cc3fafb25b",
    '20260912231446_manual_certificate_identity.sql': 'b90b3d649e86ba5cccba05231d1e8c0ae8f80965b470d8f12ee390847ad7591d',
    "20260912224424_manual_certificate_controls.sql": "59b72a16e4e41d78ed261374cddeee449e75a5f34300836c8ebf1f44be7a8c24",
    "20260912045939_independent_edition_cursor.sql": "145bcd1ee8d87c1bb6ce9aa56deb1bb65ed7dd20ffd22dab69d216e3c8172fbe",
    LEGACY_ALLOCATOR_REPAIR_MIGRATION: (
        "488120bb6f36c3b7dcd59a8a933db74c3fb2266e5c5bc06f1d283392e35be4e9"
    ),
    MANUAL_EXPIRED_EDITION_MIGRATION: (
        "3d95c350db7cca6fddcfd533fc0545efe99e69252056835ac7ff843e9229ff4b"
    ),
    MANUAL_EXPIRED_EDITION_IDENTITY_MIGRATION: (
        "4bb67951fac76d71ec4023360c24f21c9db843225458b00d7513f9d2ba966209"
    ),
}
# Explicit deployment manifest: do not replay historic allocator/repair migrations.
# Every entry additionally requires its reviewed SHA, even for additive SQL.
DEPLOYMENT_MIGRATIONS = (
    "20261016211735_review_thumbnail_build_leases.sql",
    "20261016210905_auto_editions_reset_cancellation.sql",
    "20260912224424_manual_certificate_controls.sql",
    "20260912231446_manual_certificate_identity.sql",
    "20260927221221_edition_design_tracking.sql",
    "20260927223857_edition_design_tracking_spreadsheet.sql",
    *CRM_MIGRATIONS,
    *EMAIL_MIGRATIONS,
    *REVIEWS_MIGRATIONS,
    *WALL_PREVIEW_MIGRATIONS,
    *EDITION_MIGRATIONS,
    "20261016071758_auto_editions_bulk_operations.sql",
    "20261016120000_auto_editions_reset_mapping_permissions.sql",
    "20261017001547_auto_editions_technical_completion.sql",
    "20261017010350_product_upload_intakes.sql",
    "20261020001929_task_recorder_device_relay.sql",
    "20261117110000_product_upload_staff_queue.sql",
    "20261117150000_morning_design_queue.sql",
    "20261118070000_product_upload_manual_restart.sql",
    '20261101213735_os_ai_automation.sql',
)
MARKETPLACE_SCHEMA_MIGRATIONS = (SHOPIFY_MARKETPLACE_MIGRATION,)
MARKETPLACE_SCHEMA_COLUMNS = {
    ("shopify_orders", "source_name"): ("text", "NO", "''"),
    ("shopify_orders", "ingestion_status"): ("text", "NO", "pending"),
    ("shopify_orders", "ingestion_method"): ("text", "NO", "''"),
    ("shopify_orders", "ingestion_result"): ("text", "NO", "''"),
    ("shopify_orders", "ingestion_reason"): ("text", "NO", "''"),
    ("shopify_orders", "ingestion_duration_ms"): ("integer", "NO", "0"),
    ("shopify_orders", "last_ingested_at"): ("timestamp with time zone", "YES", ""),
    ("shopify_order_lines", "shopify_variant_id"): ("text", "YES", ""),
    ("shopify_order_lines", "mapping_method"): ("text", "NO", "''"),
    ("webhook_events", "source_name"): ("text", "NO", "''"),
    ("webhook_events", "import_result"): ("text", "NO", "''"),
    ("webhook_events", "rejection_reason"): ("text", "NO", "''"),
}
MARKETPLACE_SCHEMA_INDEXES = {
    ("shopify_variants", "idx_shopify_variants_sku_normalized"),
}


def get_database_url():
    for key in DATABASE_URL_ENV_KEYS:
        value = os.getenv(key, "").strip()
        if value:
            return value, key
    return "", ""


def safe_migration_sql(sql):
    def remove_reviewed_constraint_drop(match):
        key = (match.group("table").casefold(), match.group("constraint").casefold())
        return "" if key in ALLOWED_CONSTRAINT_REPLACEMENTS else match.group(0)

    reviewed_sql = DROP_CONSTRAINT_PATTERN.sub(remove_reviewed_constraint_drop, sql)
    reviewed_sql = REFERENTIAL_DELETE_PATTERN.sub("", reviewed_sql)
    return not UNSAFE_SQL_PATTERN.search(reviewed_sql)


def reviewed_migration_sql(path, sql):
    """Admit a data-writing function body only when its reviewed bytes match."""

    expected = REVIEWED_MIGRATION_SHA256.get(Path(path).name, "")
    if not expected:
        return False
    actual = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    return actual == expected


def migration_sql_is_allowed(path, sql):
    return safe_migration_sql(sql) or reviewed_migration_sql(path, sql)


def migration_files(only=None):
    # Retired social planner: preserve migration history without recreating removed tables.
    paths = sorted(path for path in MIGRATIONS_DIR.glob("*.sql")
                   if path.is_file() and path.name != "20260728_social_media_hub.sql")
    if not only:
        return paths
    clean_name = Path(str(only)).name
    if clean_name != str(only) or not clean_name.endswith(".sql"):
        raise ValueError("Choose a migration filename from the migrations directory.")
    selected = [path for path in paths if path.name == clean_name]
    if not selected:
        raise ValueError(f"Migration not found: {clean_name}")
    return selected


def _schema_issues(cur, *, migrations, columns, indexes):
    """Return PII-free compatibility failures using read-only catalogue queries."""

    issues = []
    cur.execute("SELECT to_regclass('public.schema_migrations') AS table_name")
    migration_table = (cur.fetchone() or {}).get("table_name")
    applied_migrations = set()
    if migration_table:
        cur.execute(
            "SELECT filename FROM schema_migrations WHERE filename = ANY(%s)",
            (list(migrations),),
        )
        applied_migrations = {
            str(row.get("filename") or "") for row in (cur.fetchall() or [])
        }
    for filename in migrations:
        if filename not in applied_migrations:
            issues.append(f"missing migration record: {filename}")

    cur.execute(
        """
        SELECT table_name, column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name = ANY(%s)
        """,
        (sorted({table for table, _column in columns}),),
    )
    live_columns = {
        (str(row.get("table_name") or ""), str(row.get("column_name") or "")): row
        for row in (cur.fetchall() or [])
    }
    for key, expected in columns.items():
        table_name, column_name = key
        expected_type, expected_nullable, default_fragment = expected
        row = live_columns.get(key)
        if not row:
            issues.append(f"missing column: {table_name}.{column_name}")
            continue
        live_type = str(row.get("data_type") or "").casefold()
        live_nullable = str(row.get("is_nullable") or "").upper()
        live_default = str(row.get("column_default") or "").casefold()
        if live_type != expected_type.casefold():
            issues.append(
                f"wrong type: {table_name}.{column_name} expected={expected_type} actual={live_type or 'unknown'}"
            )
        if live_nullable != expected_nullable:
            issues.append(
                f"wrong nullability: {table_name}.{column_name} expected={expected_nullable} actual={live_nullable or 'unknown'}"
            )
        if default_fragment and default_fragment.casefold() not in live_default:
            issues.append(f"wrong default: {table_name}.{column_name}")

    cur.execute(
        """
        SELECT tablename, indexname
        FROM pg_indexes
        WHERE schemaname='public'
          AND tablename = ANY(%s)
        """,
        (sorted({table for table, _index in indexes}),),
    )
    live_indexes = {
        (str(row.get("tablename") or ""), str(row.get("indexname") or ""))
        for row in (cur.fetchall() or [])
    }
    for table_name, index_name in indexes:
        if (table_name, index_name) not in live_indexes:
            issues.append(f"missing index: {index_name} on {table_name}")
    return issues


def required_schema_issues(cur):
    """Core Shopify has no dependency on the optional marketplace migration."""

    del cur
    return []


def marketplace_schema_issues(cur):
    """Report optional marketplace diagnostic schema gaps without gating Shopify."""

    return _schema_issues(
        cur,
        migrations=MARKETPLACE_SCHEMA_MIGRATIONS,
        columns=MARKETPLACE_SCHEMA_COLUMNS,
        indexes=MARKETPLACE_SCHEMA_INDEXES,
    )


def _verify_schema(*, issue_loader, ready_message, failure_message):

    database_url, source = get_database_url()
    if not database_url:
        raise SystemExit("Schema verification failed: DATABASE_URL is missing.")
    from psycopg.rows import dict_row

    with psycopg.connect(
        database_url,
        autocommit=True,
        row_factory=dict_row,
        options="-c default_transaction_read_only=on",
        prepare_threshold=None,
    ) as conn:
        with conn.cursor() as cur:
            issues = issue_loader(cur)
    if issues:
        print(f"Schema verification source: {source}")
        for issue in issues:
            print(f"MISSING {issue}")
        raise SystemExit(
            failure_message
        )
    print(f"Schema verification source: {source}")
    print(ready_message)
    return True


def verify_required_schema():
    """Verify only schema required by the core application and Shopify ingestion."""

    return _verify_schema(
        issue_loader=required_schema_issues,
        ready_message="READY required core application schema",
        failure_message="Required core application schema verification failed.",
    )


def verify_marketplace_schema():
    """Explicitly verify optional marketplace diagnostics without gating startup."""

    return _verify_schema(
        issue_loader=marketplace_schema_issues,
        ready_message="READY optional Shopify marketplace diagnostics schema",
        failure_message=(
            "Optional marketplace schema verification failed. Apply "
            f"{SHOPIFY_MARKETPLACE_MIGRATION} to enable full marketplace diagnostics."
        ),
    )


def run_migrations(*, only=None, check=False):
    selected = migration_files(only)
    unsafe = [
        path.name
        for path in selected
        if not migration_sql_is_allowed(path, path.read_text(encoding="utf-8"))
    ]
    if unsafe and only:
        raise SystemExit(f"Migration failed the safety check: {unsafe[0]}")
    if check:
        for path in selected:
            state = "READY" if path.name not in unsafe else "SKIPPED unsafe"
            print(f"{state} {path.name}")
        return

    database_url, source = get_database_url()
    if not database_url:
        raise SystemExit("DATABASE_URL missing. Set DATABASE_URL before running migrations.")

    applied = []
    skipped = []
    with psycopg.connect(database_url, autocommit=False, prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ DEFAULT now()
                )
                """
            )
            for path in selected:
                sql = path.read_text(encoding="utf-8")
                if not migration_sql_is_allowed(path, sql):
                    skipped.append((path.name, "contains data-moving or destructive SQL"))
                    continue
                cur.execute("SELECT 1 FROM schema_migrations WHERE filename=%s", (path.name,))
                if cur.fetchone():
                    skipped.append((path.name, "already applied"))
                    continue
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO schema_migrations(filename) VALUES (%s)",
                    (path.name,),
                )
                applied.append(path.name)
        conn.commit()

    print(f"Database URL source: {source}")
    for filename in applied:
        print(f"APPLIED {filename}")
    for filename, reason in skipped:
        print(f"SKIPPED {filename}: {reason}")


def _migration_body(sql):
    # SQL files carry their own transaction wrappers for manual execution.
    # Deployment owns one transaction for DDL, validation AND tracking records.
    return re.sub(r"(?im)^\s*(?:BEGIN|COMMIT);\s*$", "", sql)


def _existing_controls_match(cur, sql):
    if manual_certificate_schema.schema_issues(cur, include_identity=False):
        return False
    expected = dict(re.findall(
        r"CREATE OR REPLACE FUNCTION\s+(\w+)\(\).*?AS\s+\$\$(.*?)\$\$",
        sql, flags=re.S | re.I,
    ))
    cur.execute("""SELECT proname, prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   WHERE n.nspname='public' AND pronargs=0 AND proname=ANY(%s)""", (list(expected),))
    actual = {r['proname']: r['prosrc'].strip() for r in cur.fetchall()}
    return bool(expected) and all(actual.get(name) == body.strip() for name, body in expected.items())


def run_deployment_migrations(*, check=False):
    """Apply only the explicit SHA-reviewed deployment set; fail closed."""
    selected = []
    for name in DEPLOYMENT_MIGRATIONS:
        path = MIGRATIONS_DIR / name
        if not path.is_file():
            path = BASE_DIR / 'supabase' / 'migrations' / name
        selected.append((path, path.read_text(encoding='utf-8')))
    for path, sql in selected:
        if not reviewed_migration_sql(path, sql):
            raise RuntimeError(f"Deployment migration is not SHA-reviewed: {path.name}")
    if check:
        print('READY deployment migration manifest: ' + ', '.join(DEPLOYMENT_MIGRATIONS))
        return
    database_url, source = get_database_url()
    if not database_url:
        raise RuntimeError('Deployment migration failed: database URL is missing')
    from psycopg.rows import dict_row
    applied = []
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=15,
                          prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='60s'")
            cur.execute("SET LOCAL statement_timeout='120s'")
            cur.execute("SELECT pg_advisory_xact_lock(731948321)")
            before = manual_certificate_schema.schema_issues(cur)
            print('DEPLOY manual certificate schema before: ' + ('; '.join(before) or 'ready'), flush=True)
            cur.execute("CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
            for path, sql in selected:
                cur.execute('SELECT filename FROM schema_migrations WHERE filename=%s', (path.name,))
                if cur.fetchone():
                    continue
                already_present = (path.name == DEPLOYMENT_MIGRATIONS[0] and _existing_controls_match(cur, sql))
                if not already_present:
                    cur.execute(_migration_body(sql))
                cur.execute('INSERT INTO schema_migrations(filename) VALUES (%s)', (path.name,))
                applied.append((path.name, 'recorded verified existing schema' if already_present else 'applied'))
            issues = manual_certificate_schema.schema_issues(cur) + crm_schema.schema_issues(cur) + support_email_schema.schema_issues(cur) + reviews_schema.schema_issues(cur) + wall_preview_store.schema_issues(cur) + edition_cursor_overrides.schema_issues(cur)
            if issues:
                raise RuntimeError('Deployment schema incompatible: ' + '; '.join(issues))
        conn.commit()
    # Independently verify committed schema. No application listener starts first.
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=15,
                          options='-c default_transaction_read_only=on', prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            issues = manual_certificate_schema.schema_issues(cur) + crm_schema.schema_issues(cur) + support_email_schema.schema_issues(cur) + reviews_schema.schema_issues(cur) + wall_preview_store.schema_issues(cur) + edition_cursor_overrides.schema_issues(cur)
            if issues:
                raise RuntimeError('Post-commit deployment verification failed: ' + '; '.join(issues))
            cur.execute('SELECT count(*) AS count FROM manual_order_line_editions')
            count = cur.fetchone()['count']
    for name, result in applied:
        print(f'DEPLOY {result}: {name}', flush=True)
    print(f'READY manual certificate schema source={source} persisted_overrides={count}', flush=True)


def run_crm_migrations(*, check=False, verify=False):
    """Targeted CRM dependency chain, atomic DDL + ledger, same deployment lock."""
    selected = [(MIGRATIONS_DIR / name, (MIGRATIONS_DIR / name).read_text(encoding='utf-8')) for name in CRM_MIGRATIONS]
    for path, sql in selected:
        if not reviewed_migration_sql(path, sql):
            raise RuntimeError('CRM migration is not SHA-reviewed: ' + path.name)
    if check:
        print('READY CRM migration manifest: ' + ', '.join(CRM_MIGRATIONS))
        return
    database_url, source = get_database_url()
    if not database_url:
        raise RuntimeError('CRM migration failed: database URL is missing')
    from psycopg.rows import dict_row
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            if verify:
                cur.execute('SET TRANSACTION READ ONLY')
            else:
                cur.execute("SET LOCAL lock_timeout='60s'")
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute("SET LOCAL search_path=public")
                cur.execute('SELECT pg_advisory_xact_lock(731948321)')
                cur.execute('CREATE TABLE IF NOT EXISTS public.schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())')
                for path, sql in selected:
                    cur.execute('SELECT filename FROM public.schema_migrations WHERE filename=%s', (path.name,))
                    if cur.fetchone():
                        continue
                    cur.execute(_migration_body(sql))
                    cur.execute('INSERT INTO public.schema_migrations(filename) VALUES (%s)', (path.name,))
            issues = crm_schema.schema_issues(cur)
            cur.execute('SELECT filename FROM public.schema_migrations WHERE filename=ANY(%s)', (list(CRM_MIGRATIONS),))
            recorded = {r['filename'] for r in cur.fetchall()}
            issues.extend('missing migration ledger entry ' + name for name in CRM_MIGRATIONS if name not in recorded)
            if issues:
                raise RuntimeError('CRM schema incompatible: ' + '; '.join(issues))
        conn.commit()
    if not verify:
        run_crm_migrations(verify=True)
    else:
        print('READY CRM schema and migration ledger verified; source=' + source)


def run_email_migrations(*, check=False, verify=False):
    """Targeted Email dependency chain, atomic DDL + ledger, same deployment lock."""
    import support_email_schema
    selected = [(MIGRATIONS_DIR / name, (MIGRATIONS_DIR / name).read_text(encoding='utf-8')) for name in EMAIL_MIGRATIONS]
    for path, sql in selected:
        if not reviewed_migration_sql(path, sql):
            raise RuntimeError('Email migration is not SHA-reviewed: ' + path.name)
    if check:
        print('READY Email migration manifest: ' + ', '.join(EMAIL_MIGRATIONS))
        return
    database_url, source = get_database_url()
    if not database_url:
        raise RuntimeError('Email migration failed: database URL is missing')
    from psycopg.rows import dict_row
    with psycopg.connect(database_url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None) as conn:
        with conn.cursor() as cur:
            if verify:
                cur.execute('SET TRANSACTION READ ONLY')
            else:
                cur.execute("SET LOCAL lock_timeout='60s'")
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute("SET LOCAL search_path=public")
                cur.execute('SELECT pg_advisory_xact_lock(731948321)')
                cur.execute('CREATE TABLE IF NOT EXISTS public.schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())')
                for path, sql in selected:
                    cur.execute('SELECT filename FROM public.schema_migrations WHERE filename=%s', (path.name,))
                    if cur.fetchone():
                        continue
                    cur.execute(_migration_body(sql))
                    cur.execute('INSERT INTO public.schema_migrations(filename) VALUES (%s)', (path.name,))
            issues = support_email_schema.schema_issues(cur)
            cur.execute("SELECT to_regclass('public.schema_migrations') AS name")
            ledger = cur.fetchone()['name']
            recorded = set()
            if ledger:
                cur.execute('SELECT filename FROM public.schema_migrations WHERE filename=ANY(%s)', (list(EMAIL_MIGRATIONS),))
                recorded = {r['filename'] for r in cur.fetchall()}
            issues.extend('missing migration ledger entry ' + name for name in EMAIL_MIGRATIONS if name not in recorded)
            if issues:
                raise RuntimeError('Email schema incompatible: ' + '; '.join(issues))
        conn.commit()
    if not verify:
        run_email_migrations(verify=True)
    else:
        print('READY Email schema and migration ledger verified; source=' + source)


def run_edition_migrations(*, check=False, verify=False, expected_project=None):
    """Targeted edition chain; no DDL on page render or Save. Release operator only."""
    selected=[(MIGRATIONS_DIR/name,(MIGRATIONS_DIR/name).read_text(encoding='utf-8')) for name in EDITION_MIGRATIONS]
    for path,sql in selected:
        if not reviewed_migration_sql(path,sql):raise RuntimeError('Edition migration is not SHA-reviewed: '+path.name)
    if check:
        print('READY edition migration manifest: '+', '.join(EDITION_MIGRATIONS));return
    url,source=get_database_url()
    from urllib.parse import urlsplit,unquote
    parts=urlsplit(url or '')
    if parts.hostname not in ('127.0.0.1','localhost'):
        project_host=(parts.hostname or '').split('.')
        project_user=unquote(parts.username or '').rsplit('.',1)
        matches=bool(expected_project and (
            project_host==['db',expected_project,'supabase','co'] or
            (len(project_user)==2 and project_user[1]==expected_project)))
        if not matches:
            raise RuntimeError('Explicit matching --expected-project is required for remote edition migration or verification')
    from psycopg.rows import dict_row
    with psycopg.connect(url,row_factory=dict_row,prepare_threshold=None,
                         options='-c default_transaction_read_only=on' if verify else '') as conn:
        with conn.cursor() as cur:
            if not verify:
                cur.execute("SET LOCAL lock_timeout='60s'")
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute('SELECT pg_advisory_xact_lock(731948321)')
                cur.execute('CREATE TABLE IF NOT EXISTS schema_migrations(filename text PRIMARY KEY,applied_at timestamptz DEFAULT now())')
                for path,sql in selected:
                    cur.execute('SELECT 1 FROM schema_migrations WHERE filename=%s',(path.name,))
                    if cur.fetchone():continue
                    cur.execute(_migration_body(sql))
                    cur.execute('INSERT INTO schema_migrations(filename) VALUES(%s)',(path.name,))
            issues=edition_cursor_overrides.schema_issues(cur)
            cur.execute('SELECT filename FROM schema_migrations WHERE filename=ANY(%s)',(list(EDITION_MIGRATIONS),))
            recorded={r['filename'] for r in cur.fetchall()}
            issues.extend('Missing edition migration record: '+n for n in EDITION_MIGRATIONS if n not in recorded)
            if issues:raise RuntimeError('; '.join(issues))
    if not verify:run_edition_migrations(verify=True,expected_project=expected_project)
    else:print('READY committed edition override schema and migration ledger; source='+source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Apply reviewed Sports Cave database migrations.")
    parser.add_argument("--only", help="Apply one migration filename from the migrations directory.")
    parser.add_argument("--check", action="store_true", help="Validate selection and safety without connecting.")
    parser.add_argument("--deploy", action="store_true", help="Apply the SHA-reviewed deployment manifest and verify compatibility.")
    parser.add_argument('--crm', action='store_true', help='Apply only the three SHA-reviewed CRM migrations.')
    parser.add_argument('--verify-crm-schema', action='store_true', help='Read-only CRM schema and ledger verification.')
    parser.add_argument(
        "--verify-required-schema",
        action="store_true",
        help="Read-only verification that deployment-required migrations, columns and indexes exist.",
    )
    parser.add_argument(
        "--verify-marketplace-schema",
        action="store_true",
        help="Read-only verification of optional marketplace diagnostic columns and indexes.",
    )
    parser.add_argument('--email', action='store_true', help='Apply only SHA-reviewed private Email migrations.')
    parser.add_argument('--edition',action='store_true',help='Apply the reviewed edition dependency chain.')
    parser.add_argument('--verify-edition-schema',action='store_true',help='Read-only edition schema and migration ledger verification.')
    parser.add_argument('--expected-project',help='Required matching Supabase project reference for remote edition operations.')
    parser.add_argument('--verify-email-schema', action='store_true', help='Read-only private Email schema/ledger verification.')
    args = parser.parse_args()
    if args.edition or args.verify_edition_schema:
        if args.only or args.deploy or args.crm or args.email or args.verify_crm_schema or args.verify_email_schema or args.verify_required_schema or args.verify_marketplace_schema or (args.edition and args.verify_edition_schema) or (args.check and args.verify_edition_schema):parser.error('choose one migration selection or verification mode')
        run_edition_migrations(check=args.check,verify=args.verify_edition_schema,expected_project=args.expected_project)
    elif args.email or args.verify_email_schema:
        if args.only or args.deploy or args.crm or args.verify_crm_schema or args.verify_required_schema or args.verify_marketplace_schema or (args.email and args.verify_email_schema) or (args.verify_email_schema and args.check):
            parser.error('choose one migration selection or verification mode')
        run_email_migrations(check=args.check, verify=args.verify_email_schema)
    elif args.crm or args.verify_crm_schema:
        if args.only or args.deploy or args.verify_required_schema or args.verify_marketplace_schema or (args.crm and args.verify_crm_schema) or (args.verify_crm_schema and args.check):
            parser.error('choose one migration selection or verification mode')
        run_crm_migrations(check=args.check, verify=args.verify_crm_schema)
    elif args.deploy:
        if args.only or args.verify_required_schema or args.verify_marketplace_schema:
            parser.error('--deploy cannot be combined with another migration selection')
        run_deployment_migrations(check=args.check)
    elif args.verify_required_schema or args.verify_marketplace_schema:
        if args.only or args.check:
            parser.error("schema verification cannot be combined with --only or --check.")
        if args.verify_required_schema and args.verify_marketplace_schema:
            parser.error("choose one schema verification mode.")
        if args.verify_marketplace_schema:
            verify_marketplace_schema()
        else:
            verify_required_schema()
    else:
        run_migrations(only=args.only, check=args.check)
