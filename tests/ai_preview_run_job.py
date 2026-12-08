"""Run one queued AI job in the isolated synthetic full-app preview only."""
import os
from pathlib import Path
import sys
import threading

assert Path('/.dockerenv').exists() and os.getenv('AI_ISOLATED_ACCEPTANCE')=='20261101-d2835a7c'
assert os.environ.get('DATABASE_URL')=='postgresql://postgres@ai-db:5432/ai_acceptance?sslmode=disable'
assert not any(os.getenv(k) for k in ('OPENAI_API_KEY','SHOPIFY_ACCESS_TOKEN','META_ACCESS_TOKEN','SMTP_PASSWORD'))
sys.path[:0]=['/source','/runtime/deps']
import dotenv
dotenv.load_dotenv=lambda *args,**kwargs:False
os.environ['SPORTS_CAVE_AI_WORKER_ENABLED']='1'
from os_ai.store import Store
from os_ai.jobs import Jobs
from os_ai.worker import process
store=Store()
assert not store.config()['enabled']
job=Jobs(store).claim()
if job:
    process(job,store,threading.Event())
    print([(r['kind'],r['status'],r['error_code']) for r in Jobs(store).list(job['owner_id'])])
else:print('No pending job.')
