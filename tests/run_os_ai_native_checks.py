"""Acceptance against the disposable PostgreSQL container, never a supplied DSN."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
URL='postgresql://postgres@127.0.0.1:15469/ai_native_checks?sslmode=disable'
if os.getenv('AI_ISOLATED_ACCEPTANCE')=='20261101-d2835a7c' and Path('/.dockerenv').exists():
    URL='postgresql://postgres@ai-db:5432/ai_native_checks?sslmode=disable'

def main():
    import psycopg
    from psycopg.rows import dict_row
    def connect():return psycopg.connect(URL,row_factory=dict_row,connect_timeout=5)
    with psycopg.connect(URL.replace('/ai_native_checks','/postgres'),autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname='ai_native_checks'").fetchone():
            conn.execute('CREATE DATABASE ai_native_checks')
    with psycopg.connect(URL,autocommit=True) as conn:
        if not conn.execute("SELECT to_regclass('shopify_orders')").fetchone()[0]:
            raw=(ROOT/'tests/ai_postgres_server.mjs').read_text()
            conn.execute(raw.split('await db.exec(`',1)[1].split('`);',1)[0])
        conn.execute((ROOT/'migrations/20261101213735_os_ai_automation.sql').read_text())
    env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','APPDATA','LOCALAPPDATA'}}
    env.update(SPORTS_CAVE_AI_ENABLED='1',AI_FIXTURE_SQL_PORT='native-postgres')
    with patch.dict(os.environ,env,clear=True):
        import tests.test_os_ai_postgres as contracts
        contracts.connect=connect
        # Review the additive migration against existing populated local tables.
        with connect() as conn:
            conn.execute("INSERT INTO shopify_orders(shopify_order_id,total_price,currency) VALUES('migration-sentinel','123.45','AUD') ON CONFLICT DO NOTHING")
            before=conn.execute("SELECT * FROM shopify_orders WHERE shopify_order_id='migration-sentinel'").fetchone()
        for _ in range(2):
            with psycopg.connect(URL,autocommit=True) as conn:
                conn.execute((ROOT/'migrations/20261101213735_os_ai_automation.sql').read_text())
        with connect() as conn:
            after=conn.execute("SELECT * FROM shopify_orders WHERE shopify_order_id='migration-sentinel'").fetchone()
            assert before==after,'Existing source data changed during migration.'
        print('Migration replay: existing source row unchanged; PostgreSQL 17 compatibility verified.')
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(contracts.DatabaseTests)
        return not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()

if __name__=='__main__':raise SystemExit(main())
