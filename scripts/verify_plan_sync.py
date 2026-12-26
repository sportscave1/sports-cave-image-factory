"""Exact-candidate Plan acceptance in the reviewed network-isolated Docker preview."""
import argparse
import base64
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts/studio'),str(ROOT)]
import preview_runtime
import preview_export
import studio


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id',required=True);parser.add_argument('--owner',required=True)
    parser.add_argument('--baseline',required=True);parser.add_argument('--diagnose',action='store_true')
    args=parser.parse_args()
    folder=ROOT/'output/daily-speed';folder.mkdir(parents=True,exist_ok=True)
    runtime=preview_runtime.Preview(studio.DEFAULT_HOME,args.id,args.owner)
    evidence=dict(commit=studio.git(ROOT,'rev-parse','HEAD'),base=args.baseline,purpose='performance',
                  phase2_verified=False,functional_checks_passed=False)
    def execute(script,timeout=300):
        cp=subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,
            'python','-B','-'],input=script.encode(),capture_output=True,timeout=timeout,**studio.quiet_process())
        with (folder/'acceptance-running.log').open('ab') as log:log.write(cp.stdout+cp.stderr)
        if cp.returncode:raise RuntimeError((cp.stdout+cp.stderr).decode(errors='replace')[-6000:])
        return cp.stdout.decode()
    try:
        runtime.start();evidence['policy']=runtime.evidence;evidence['source_manifest']=runtime.manifest
        evidence['contracts']=execute((ROOT/'scripts/speed_preview_contract.py').read_text())
        paths=['scripts/benchmark_plan_sync.py','data/seo_citations_legacy_v1.json']
        if not args.diagnose:paths+=['tests/test_plan_sync_speed.py','tests/test_seo_phase1.py','tests/test_prodigi_reset_selection.py']
        paths+=studio.git(ROOT,'ls-files','prompts').splitlines()
        payload={p:(ROOT/p).read_text(encoding='utf-8-sig') for p in paths}
        for p in studio.git(ROOT,'ls-files','windows-upload-companion').splitlines():
            if p.endswith('.js'):
                payload[p]=preview_export.sanitise_source(p,(ROOT/p).read_bytes())[0].decode()
        payload['tests/__init__.py']=''
        payload['plan_baseline.py']=studio.git(ROOT,'show',args.baseline+':seo_phase1_store.py')
        payload['tests/reset_selection_baseline.py']=studio.git(ROOT,'show',args.baseline+':tests/test_prodigi_reset_selection.py')
        payload['tests/prodigi_scope_baseline.py']=studio.git(ROOT,'show',args.baseline+':tests/test_prodigi_preparation.py')
        payload['tests/prodigi_scope_candidate.py']=(ROOT/'tests/test_prodigi_preparation.py').read_text()
        payload['windows-upload-companion/manifest.json']=(ROOT/'windows-upload-companion/manifest.json').read_text()
        payload['os_pages.py']=preview_export.sanitise_source('os_pages.py',(ROOT/'os_pages.py').read_bytes())[0].decode()
        execute('import pathlib\ndata='+repr(payload)+"\nfor n,s in data.items():\n p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)\n")
        # Independently reproduce current-main's stale manifest assertion and
        # execute the maintained exact-scope gate, including six unsafe mutants.
        evidence['supplier_scope_contract']=execute('''import ast,json,copy,sys
sys.path.insert(0,'/tmp/source')
from pathlib import Path
names={'test_normal_dashboard_link_and_companion_login_isolation','_assert_prodigi_script_scope','test_supplier_channel_scope_rejects_widening'}
for variant in ('baseline','candidate'):
 path=Path('/tmp/source/tests/prodigi_scope_'+variant+'.py')
 tree=ast.parse(path.read_text());tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
 scope={'Path':Path,'json':json,'deepcopy':copy.deepcopy,'__file__':str(path)}
 exec(compile(tree,str(path),'exec'),scope)
 try:scope['test_normal_dashboard_link_and_companion_login_isolation']()
 except AssertionError:
  assert variant=='baseline';print('Current-main failure independently reproduced')
 else:assert variant=='candidate'
 if variant=='candidate':scope['test_supplier_channel_scope_rejects_widening']();print('Exact supplier scopes and six widening rejections passed')
''')
        evidence['reset_fixture_reproduction']=execute('''import sys,os
sys.path.insert(0,'/tmp/source');os.chdir('/tmp/source')
from tests.reset_selection_baseline import SelectionResetTests
try:SelectionResetTests().test_ordinary_selection_does_not_create_reset_authority()
except NameError as error:
 assert error.name=='missing_window';print('Inherited reset-selection fixture NameError independently reproduced')
else:raise AssertionError('Expected historical fixture failure was not reproduced')
''')
        print('Seven paired actual SharedSEOStore.load workloads',flush=True)
        evidence['comparison']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_plan_sync as b;print(json.dumps(b.run()))"))
        print('Seven actual populated Plan renderer task selections',flush=True)
        evidence['workflow']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_plan_sync as b;print(json.dumps(b.workflow()))"))
        if args.diagnose:
            print(json.dumps(evidence['comparison'],indent=2));print(json.dumps(evidence['workflow'],indent=2));return
        evidence['focused_tests']=execute("import sys,os,unittest;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];os.chdir('/tmp/source');r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['tests.test_plan_sync_speed','tests.test_seo_phase1','tests.test_prodigi_reset_selection']));assert r.wasSuccessful() and not r.skipped;print('TESTS='+str(r.testsRun))")
        execute('''import os,signal,pathlib
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=os.getpid():
  try:
   if any(x in (p/'cmdline').read_bytes() for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
        print('Desktop/mobile cold contexts and strict visual parity',flush=True)
        evidence['browser']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_plan_sync as b;print(json.dumps(b.browser()))",240))
        evidence['baseline_samples_ms']=evidence['workflow']['baseline']
        evidence['candidate_samples_ms']=evidence['workflow']['candidate']
        assert statistics.median(evidence['candidate_samples_ms']) < statistics.median(evidence['baseline_samples_ms'])
        samples=evidence['comparison']['1000']
        assert statistics.median(samples['candidate']) < .85*statistics.median(samples['baseline'])
        for count in ('0','1','10'):
            small=evidence['comparison'][count]
            assert statistics.median(small['candidate']) < statistics.median(small['baseline'])+1
        evidence.update(phase2_verified=True,functional_checks_passed=True,behaviour_preserved=True)
        print(json.dumps({k:v for k,v in evidence.items() if k not in ('policy','source_manifest','contracts','focused_tests')},indent=2),flush=True)
    finally:
        if runtime.container_id:
            try:
                frames=json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/plan-speed-evidence').glob('*.png')}))",30))
                for name,data in frames.items():(folder/name).write_bytes(base64.b64decode(data))
            except Exception:pass
        try:
            for attempt in range(30):
                try:runtime.stop();break
                except RuntimeError as error:
                    if not str(error).startswith('Registry occupied.') or attempt==29:raise
                    time.sleep(1)
        finally:(folder/('diagnosis.json' if args.diagnose else 'acceptance.json')).write_text(json.dumps(evidence,indent=2))


if __name__=='__main__':main()
