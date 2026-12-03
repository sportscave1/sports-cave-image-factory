"""Warm at most one already-authorised JPG, with no supplier action or capability."""
import tempfile
from companion_poll_transaction import connection
import prodigi_preparation as prep


def run():
    from auto_editions_asset_cache import output_assets
    from prodigi_artwork import fetch
    with connection(prep.connect) as conn,conn.cursor() as q:
        q.execute("""SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status'='Awaiting browser upload' AND value->>'browser_requested'='true'
            AND NOT value ? 'browser' AND NOT value ? 'submission'
            AND NOT COALESCE((value->>'hidden')::boolean,false) ORDER BY updated_at LIMIT 1""")
        row=q.fetchone()
    if not row:return False
    output=(row['value'].get('snapshot') or {}).get('output') or {}
    if type(output.get('bytes')) is not int or not 0<output['bytes']<=128*1024*1024:return False
    with output_assets.lock:
        if output_assets.entries.get(output.get('sha256')) is not None:return False
    with tempfile.TemporaryDirectory(prefix='sc-orders-prefetch-') as folder:
        fetch({'output':output},folder)
    return True
