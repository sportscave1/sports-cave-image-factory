"""Create only disposable synthetic state for full-app acceptance."""
import os
import sys
from pathlib import Path

if os.getenv('AI_ISOLATED_ACCEPTANCE') != '20261101-d2835a7c' or not Path('/.dockerenv').exists():
    raise RuntimeError('Run inside the isolated acceptance container only.')
sys.path.insert(0,'/source')
import psycopg
from psycopg.rows import dict_row
url=os.environ['DATABASE_URL']
if not url.startswith('postgresql://postgres@ai-db:5432/'):
    raise RuntimeError('Disposable fixture required.')
with psycopg.connect(url,autocommit=True) as conn:
    conn.execute("CREATE ROLE anon")
    conn.execute("CREATE ROLE authenticated")
    # Same synthetic source schema used by the offline contracts.
    raw=Path('/source/tests/ai_postgres_server.mjs').read_text()
    schema=raw.split('await db.exec(`',1)[1].split('`);',1)[0]
    conn.execute(schema)
    conn.execute(Path('/source/migrations/20261101213735_os_ai_automation.sql').read_text())
import os_accounts
os_accounts.DEFAULT_STORE.ensure_schema()
admin=os_accounts.bootstrap_first_admin('preview-admin','Local-AI-fixture-2026!',display_name='LOCAL SYNTHETIC PREVIEW')
from os_ai.store import Store
from os_ai.common import DEFAULT_CONFIG
import copy
cfg=copy.deepcopy(DEFAULT_CONFIG)
cfg['model']='not-configured'
Store().save_config(cfg,str(admin['id']))
print('Disposable schema and synthetic administrator ready; AI and policies disabled.')
