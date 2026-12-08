"""Run synthetic SQL/module tests with an allowlisted environment and no app startup."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import queue

ROOT = Path(__file__).resolve().parents[1]

def main():
    env = {key:value for key,value in os.environ.items() if key.upper() in
        {'PATH','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','APPDATA','LOCALAPPDATA'}}
    env['AI_FIXTURE_TOKEN'] = secrets.token_hex(24)
    env['SPORTS_CAVE_AI_ENABLED'] = '1'
    server = subprocess.Popen(['node','tests/ai_postgres_server.mjs'],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    output = queue.Queue()
    threading.Thread(target=lambda:output.put(server.stdout.readline()),daemon=True).start()
    try:
        line = output.get(timeout=40)
        if not line:
            print(server.stderr.read(3000))
            raise RuntimeError('Synthetic SQL fixture failed to start.')
        env['AI_FIXTURE_SQL_PORT'] = str(json.loads(line)['port'])
        result = subprocess.run([sys.executable,'-m','unittest','tests.test_os_ai_service','tests.test_os_ai_core',
                                 'tests.test_os_ai_postgres','tests.test_os_ai_ui','-v'],cwd=ROOT,env=env)
        return result.returncode
    finally:
        server.terminate()
        try:server.wait(timeout=5)
        except subprocess.TimeoutExpired:server.kill();server.wait()

if __name__=='__main__':
    raise SystemExit(main())
