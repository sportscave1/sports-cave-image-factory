"""Exact-candidate SEO review acceptance in the reviewed network-isolated preview."""
import argparse
import base64
import json
import io
import tarfile
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts/studio'),str(ROOT)]
import preview_runtime
import studio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id',required=True); parser.add_argument('--owner',required=True)
    parser.add_argument('--baseline',required=True)
    parser.add_argument('--diagnose',action='store_true')
    parser.add_argument('--test-python',required=True,help='Provisioned Python holding pure test dependencies for offline transfer')
    args = parser.parse_args()
    folder = ROOT/'output/daily-speed'; folder.mkdir(parents=True,exist_ok=True)
    runtime = preview_runtime.Preview(studio.DEFAULT_HOME,args.id,args.owner)
    evidence = dict(commit=studio.git(ROOT,'rev-parse','HEAD'),base=args.baseline,purpose='performance',
                    phase2_verified=False,functional_checks_passed=False)
    def execute(script,timeout=300):
        cp = subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,
                             'python','-B','-'],input=script.encode(),capture_output=True,timeout=timeout,
                            **studio.quiet_process())
        with (folder/'acceptance-running.log').open('ab') as log: log.write(cp.stdout+cp.stderr)
        if cp.returncode: raise RuntimeError((cp.stdout+cp.stderr).decode(errors='replace')[-6000:])
        return cp.stdout.decode()
    try:
        runtime.start(); evidence['policy']=runtime.evidence; evidence['source_manifest']=runtime.manifest
        evidence['contracts']=execute((ROOT/'scripts/speed_preview_contract.py').read_text())
        paths=['tests/home_refresh_fixture.py','tests/test_home_manual_streamlit.py','tests/test_brief_opportunity_upgrade.py','tests/test_auto_editions_jobs.py','tests/test_ads_status_reliability_browser.py','data/seo_citations_legacy_v1.json','scripts/benchmark_seo_review.py','tests/test_seo_review_speed.py','tests/test_seo_blog_review.py','tests/test_seo_phase1.py']
        paths += studio.git(ROOT,'ls-files','prompts').splitlines()
        payload={p:(ROOT/p).read_text(encoding='utf-8-sig') for p in paths}
        payload['tests/__init__.py']=''
        # Only browser executable selection differs in the offline image.
        home_test='tests/test_home_manual_streamlit.py'
        launch='launch(headless=True,args=["--no-sandbox","--disable-dev-shm-usage","--num-raster-threads=1"])'
        payload[home_test]=payload[home_test].replace('launch(channel="chrome")',launch).replace('launch(channel="msedge", headless=True)',launch)
        payload['review_baseline.py']=studio.git(ROOT,'show',args.baseline+':seo_phase1.py')
        execute('import pathlib\ndata='+repr(payload)+'''\nfor n,s in data.items():
 p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)
''')
        # Copy only pure test packages; no credentials, app settings or site startup.
        test_archive=io.BytesIO()
        with tarfile.open(fileobj=test_archive,mode='w') as archive:
            for package in ('pytest','_pytest','pluggy','iniconfig','packaging','pygments','py'):
                location=Path(subprocess.check_output([args.test_python,'-I','-B','-c',
                    'import importlib.util,pathlib;print(pathlib.Path(importlib.util.find_spec('+repr(package)+').origin))'],text=True).strip())
                if location.name=='__init__.py':
                    location=location.parent
                    for source in location.rglob('*.py'):
                        archive.add(source,arcname='testlib/'+package+'/'+source.relative_to(location).as_posix())
                else:archive.add(location,arcname='testlib/'+location.name)
        cp=subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,'python','-B','-c',
            "import sys,tarfile;tarfile.open(fileobj=sys.stdin.buffer,mode='r|').extractall('/tmp',filter='data')"],input=test_archive.getvalue(),capture_output=True,timeout=30,**studio.quiet_process())
        if cp.returncode:raise RuntimeError(cp.stderr.decode(errors='replace'))
        if not args.diagnose: evidence['focused_tests']=execute("import sys,unittest;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.test_seo_review_speed'));assert r.wasSuccessful() and not r.skipped;print('TESTS='+str(r.testsRun))")
        if not args.diagnose: evidence['existing_tests']=execute("import sys;sys.path[:0]=['/tmp/testlib','/tmp/source','/tmp/source/scripts'];import pytest;assert pytest.main(['-q','-p','no:cacheprovider','/tmp/source/tests/test_seo_blog_review.py','/tmp/source/tests/test_seo_phase1.py'])==0")
        print('Running seven paired review workloads and parity/concurrency/soak',flush=True)
        evidence['comparison']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_review as b
print(json.dumps(b.run(diagnose={diagnose})))
'''.replace('{diagnose}',str(args.diagnose))))
        if args.diagnose:
            print(json.dumps(evidence['comparison'],indent=2),flush=True)
            return
        print('Running actual populated live Article review renderer',flush=True)
        evidence['workflow']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_review as b
print(json.dumps(b.streamlit_workflow()))
'''))
        # Stop this runtime's initial idle browser before the synthetic server.
        execute('''import os,signal,pathlib
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=os.getpid():
  try:
   if any(x in (p/'cmdline').read_bytes() for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
        evidence['home_fixture_tests']=execute("import sys,os;sys.path[:0]=['/tmp/testlib','/tmp/source'];os.environ['PYTHONPATH']='/tmp/testlib:/tmp/source';import pytest;assert pytest.main(['-q','-p','no:cacheprovider','/tmp/source/tests/test_home_manual_streamlit.py'])==0",180)
        print('Running desktop/mobile cold contexts and strict visual parity',flush=True)
        evidence['browser']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_seo_review as b
print(json.dumps(b.browser()))
''',240))
        timings=evidence['workflow']
        evidence['baseline_samples_ms']=timings['baseline'];evidence['candidate_samples_ms']=timings['candidate']
        assert statistics.median(timings['candidate']) < statistics.median(timings['baseline'])
        cpu=evidence['comparison']['workloads']['200']['samples_ms']
        assert statistics.median(cpu['candidate']) < .9*statistics.median(cpu['baseline'])
        evidence.update(phase2_verified=True,functional_checks_passed=True,behaviour_preserved=True)
        print(json.dumps({k:v for k,v in evidence.items() if k not in
            ('policy','source_manifest','contracts','focused_tests')},indent=2),flush=True)
    finally:
        if runtime.container_id:
            try:
                frames=json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/review-speed-evidence').glob('*.png')}))",30))
                for name,data in frames.items(): (folder/name).write_bytes(base64.b64decode(data))
            except Exception: pass
        runtime.stop()
        (folder/('diagnosis.json' if args.diagnose else 'acceptance.json')).write_text(json.dumps(evidence,indent=2))


if __name__ == '__main__': main()
