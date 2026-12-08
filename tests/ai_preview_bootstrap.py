"""Full-app acceptance entry point. Run only inside the isolated Docker fixture.

No production entry point imports this module. It retains the real app, router,
account database and UI while disabling unrelated business lifecycle consumers.
"""
import os
import sys
from pathlib import Path

if os.getenv('AI_ISOLATED_ACCEPTANCE') != '20261101-d2835a7c':
    raise RuntimeError('Use the isolated acceptance container.')
if not Path('/.dockerenv').exists() or not os.environ['DATABASE_URL'].startswith('postgresql://postgres@ai-db:5432/'):
    raise RuntimeError('Disposable local database required.')
if any(os.getenv(name) for name in ('OPENAI_API_KEY','SHOPIFY_ACCESS_TOKEN','META_ACCESS_TOKEN','SMTP_PASSWORD','RENDER')):
    raise RuntimeError('Provider credentials are prohibited in this preview.')

os.chdir('/source')
sys.path.insert(0, '/source')
sys.path.insert(0, '/runtime/deps')
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False

# These existing lifecycle hooks send mail or process edition jobs. They are not
# part of AI page acceptance. Docker's internal network independently blocks egress.
import support_email_idle
support_email_idle.IdleLifecycle = lambda app: app
import auto_editions_bulk_runtime
auto_editions_bulk_runtime.ReviewLifecycle = lambda app: app

import uvicorn
from sports_cave_server import app
uvicorn.run(app, host='0.0.0.0', port=8501, log_level='warning')
