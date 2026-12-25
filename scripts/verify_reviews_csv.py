"""Exact-candidate Reviews CSV acceptance in the reviewed network-isolated preview."""
import argparse
import base64
import json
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
        paths=['scripts/benchmark_reviews_csv.py','tests/test_reviews_csv_speed.py']
        paths += studio.git(ROOT,'ls-files','prompts').splitlines()
        payload={p:(ROOT/p).read_text(encoding='utf-8-sig') for p in paths}
        payload['tests/__init__.py']=''
        # Execute three existing pure CSV/model contracts without importing their
        # unrelated database/provider fixtures or starting any worker module.
        import ast
        original=(ROOT/'tests/test_reviews.py').read_text(encoding='utf-8')
        methods={'test_utf8_csv_mapping_and_plain_text','test_manual_mapping_and_duplicate_missing_date_stability','test_invalid_rating_text_date_and_file_limits'}
        klass=next(n for n in ast.parse(original).body if isinstance(n,ast.ClassDef) and n.name=='ModelTests')
        selected=[n for n in klass.body if isinstance(n,ast.FunctionDef) and n.name in methods]
        assert len(selected)==3
        payload['tests/csv_existing.py']='import unittest\nfrom reviews_model import normalize,auto_mapping\nfrom reviews_import import read_csv\nclass ModelTests(unittest.TestCase):\n'+'\n'.join('\n'.join(original.splitlines()[n.lineno-1:n.end_lineno]) for n in selected)+'\n'

        payload['reviews_csv_baseline.py']=studio.git(ROOT,'show',args.baseline+':reviews_page.py')
        execute('import pathlib\ndata='+repr(payload)+'''\nfor n,s in data.items():
 p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)
''')
        if not args.diagnose: evidence['focused_tests']=execute("import sys,unittest;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['tests.test_reviews_csv_speed','tests.csv_existing']));assert r.wasSuccessful() and not r.skipped;print('TESTS='+str(r.testsRun))")
        print('Running seven paired CSV workloads',flush=True)
        evidence['comparison']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_reviews_csv as b
print(json.dumps(b.run(diagnose={diagnose})))
'''.replace('{diagnose}',str(args.diagnose))))

        print('Running actual populated Streamlit Reviews importer and CSV readiness',flush=True)
        evidence['workflow']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_reviews_csv as b
print(json.dumps(b.streamlit_workflow()))
'''))
        if args.diagnose:
            print(json.dumps(evidence['workflow'],indent=2),flush=True)
            return
        # Stop this runtime's initial idle browser before the synthetic server.
        execute('''import os,signal,pathlib
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=os.getpid():
  try:
   if any(x in (p/'cmdline').read_bytes() for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
        print('Running desktop/mobile cold contexts and strict visual parity',flush=True)
        evidence['browser']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_reviews_csv as b
print(json.dumps(b.browser()))
''',240))
        timings=evidence['workflow']
        evidence['baseline_samples_ms']=timings['baseline'];evidence['candidate_samples_ms']=timings['candidate']
        assert statistics.median(timings['candidate']) < statistics.median(timings['baseline'])
        cpu=evidence['comparison']['workloads']['10000']['samples_ms']
        assert statistics.median(cpu['candidate']) < .9*statistics.median(cpu['baseline'])
        evidence.update(phase2_verified=True,functional_checks_passed=True,behaviour_preserved=True)
        print(json.dumps({k:v for k,v in evidence.items() if k not in
            ('policy','source_manifest','contracts','focused_tests')},indent=2),flush=True)
    finally:
        if runtime.container_id:
            try:
                frames=json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/csv-speed-evidence').glob('*.png')}))",30))
                for name,data in frames.items(): (folder/name).write_bytes(base64.b64decode(data))
            except Exception: pass
        try:
            runtime.stop()
        finally:
            (folder/('diagnosis.json' if args.diagnose else 'acceptance.json')).write_text(json.dumps(evidence,indent=2))


if __name__ == '__main__': main()
