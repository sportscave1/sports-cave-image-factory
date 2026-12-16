"""Exact-candidate SEO acceptance in the existing network-isolated Docker preview."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts/studio'), str(ROOT)]
import preview_runtime
import studio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id', required=True)
    parser.add_argument('--owner', required=True)
    parser.add_argument('--baseline', required=True)
    args = parser.parse_args()
    folder = ROOT/'output/daily-speed'; folder.mkdir(parents=True, exist_ok=True)
    runtime = preview_runtime.Preview(studio.DEFAULT_HOME, args.id, args.owner)
    evidence = dict(commit=studio.git(ROOT, 'rev-parse', 'HEAD'), base=args.baseline,
                    purpose='performance', phase2_verified=False, functional_checks_passed=False)
    def execute(script, timeout=300):
        cp = subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,
                             'python','-B','-'], input=script.encode(), capture_output=True, timeout=timeout,
                            **studio.quiet_process())
        with (folder/'acceptance-running.log').open('ab') as log: log.write(cp.stdout+cp.stderr)
        if cp.returncode: raise RuntimeError((cp.stdout+cp.stderr).decode(errors='replace')[-6000:])
        return cp.stdout.decode()
    try:
        runtime.start(); evidence['policy'] = runtime.evidence; evidence['source_manifest'] = runtime.manifest
        evidence['contracts'] = execute((ROOT/'scripts/speed_preview_contract.py').read_text())
        paths = ['scripts/benchmark_seo_saved_work.py', 'scripts/seo_phase1_devdata.py',
                 'tests/test_seo_phase1.py','tests/test_seo_phase1_shared.py','tests/test_seo_saved_work_speed.py']
        paths += studio.git(ROOT,'ls-files','migrations').splitlines()
        payload = {p:(ROOT/p).read_text(encoding='utf-8-sig') for p in paths}
        payload['tests/__init__.py'] = ''
        payload['data/seo_citations_legacy_v1.json'] = json.dumps({
            'import_version':'legacy-citation-tracker-v1', 'source_rows':1,
            'records':[{'id':'synthetic-citation','profile_url':'https://example.test/citation',
                        'canonical_profile_url':'https://example.test/citation','status':'Pending Verification'}]})
        payload['seo_saved_baseline.py'] = studio.git(ROOT,'show',args.baseline+':seo_phase1.py')
        execute('import pathlib\ndata='+repr(payload)+'''\nfor n,s in data.items():
 p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)
''')
        print('Running isolated SEO functional/PostgreSQL contracts', flush=True)
        evidence['focused_tests'] = execute('''import sys,os,unittest,psycopg
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
from psycopg.rows import dict_row
import scripts.seo_phase1_devdata as fixture
fixture.DSN='postgresql://studio@127.0.0.1:55432/studio?sslmode=disable'
fixture.connect=lambda:psycopg.connect(fixture.DSN,row_factory=dict_row)
os.environ['SEO_PHASE1_TEST_POSTGRES']='1'
suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(n) for n in
 ['tests.test_seo_phase1','tests.test_seo_saved_work_speed','tests.test_seo_phase1_shared'])
r=unittest.TextTestRunner(verbosity=2).run(suite)
assert r.wasSuccessful() and not r.skipped
print('SEO_TESTS='+str(r.testsRun))
''')
        print('Running seven paired populated reconciliations', flush=True)
        evidence['comparison'] = json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_saved_work as b
print(json.dumps(b.run('/tmp/source/seo_saved_baseline.py')))
'''))
        (folder/'comparison.json').write_text(json.dumps(evidence['comparison'],indent=2))
        print('Running populated PostgreSQL load and Plan UI acceptance', flush=True)
        evidence['workflow'] = json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_saved_work as b
print(json.dumps(b.workflow('/tmp/source/seo_saved_baseline.py')))
'''))
        timings=evidence['comparison']['timings']
        assert statistics.median(timings['2000']['candidate']) < .5*statistics.median(timings['2000']['baseline'])
        for count in ('0','2','20'):
            assert statistics.median(timings[count]['candidate']) <= statistics.median(timings[count]['baseline'])+1
        loads=evidence['workflow']['load_timings']
        assert statistics.median(loads['candidate']) < .8*statistics.median(loads['baseline'])
        # Retire only this preview's idle OS browser before the synthetic UI server.
        execute('''import os,signal,pathlib
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=os.getpid():
  try:
   if any(x in (p/'cmdline').read_bytes() for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
        evidence['browser'] = json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_saved_work as b
print(json.dumps(b.browser()))
''',180))
        frames = json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/seo-speed-evidence').glob('*.png')}))"))
        for name,data in frames.items(): (folder/name).write_bytes(base64.b64decode(data))
        evidence.update(phase2_verified=True, functional_checks_passed=True, behaviour_preserved=True)
        evidence['baseline_samples_ms'] = evidence['workflow']['load_timings']['baseline']
        evidence['candidate_samples_ms'] = evidence['workflow']['load_timings']['candidate']
        print(json.dumps({k:v for k,v in evidence.items() if k not in ('policy','source_manifest','contracts','focused_tests','comparison')},indent=2),flush=True)
    finally:
        if runtime.container_id:
            try:
                frames = json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/seo-speed-evidence').iterdir() if p.suffix in ('.png','.json')}))",30))
                for name,data in frames.items(): (folder/name).write_bytes(base64.b64decode(data))
            except Exception:
                pass
        runtime.stop()
        (folder/'acceptance.json').write_text(json.dumps(evidence,indent=2))


if __name__ == '__main__': main()
