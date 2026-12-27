"""Exact revision inbox acceptance in the reviewed Docker boundary."""
import argparse
import base64
import json
from pathlib import Path
import statistics
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts/studio'),str(ROOT)]
import preview_runtime
import preview_export
import studio

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--id',required=True);p.add_argument('--owner',required=True)
    p.add_argument('--baseline',required=True);p.add_argument('--diagnose',action='store_true')
    args=p.parse_args();out=ROOT/'output/daily-speed';out.mkdir(parents=True,exist_ok=True)
    runtime=preview_runtime.Preview(studio.DEFAULT_HOME,args.id,args.owner)
    evidence=dict(commit=studio.git(ROOT,'rev-parse','HEAD'),base=args.baseline,purpose='performance',phase2_verified=False,functional_checks_passed=False)
    def execute(script,timeout=300,log_output=True):
        cp=subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,'python','-B','-'],input=script.encode(),capture_output=True,timeout=timeout,**studio.quiet_process())
        if log_output:
            with (out/'acceptance-running.log').open('ab') as log:log.write(cp.stdout+cp.stderr)
        if cp.returncode:raise RuntimeError((cp.stdout+cp.stderr).decode(errors='replace')[-7000:])
        return cp.stdout.decode()
    try:
        runtime.start();evidence['policy']=runtime.evidence;evidence['source_manifest']=runtime.manifest
        evidence['contracts']=execute((ROOT/'scripts/speed_preview_contract.py').read_text())
        paths=['scripts/benchmark_marketplace_inbox.py']
        if not args.diagnose:paths+=['tests/test_marketplace.py','tests/marketplace_storage_fakes.py','tests/test_marketplace_accounts.py','tests/test_marketplace_notifications.py','tests/test_marketplace_inbox_speed.py']
        payload={n:(ROOT/n).read_text(encoding='utf-8-sig') for n in paths}
        payload['tests/__init__.py']=''
        payload['inbox_baseline.py']=studio.git(ROOT,'show',args.baseline+':marketplace_chat.py')
        for n in studio.git(ROOT,'ls-files','static/marketplace').splitlines():
            if Path(n).suffix in ('.css','.js','.json','.svg'):payload[n]=(ROOT/n).read_text(encoding='utf-8-sig')
        execute('import pathlib\ndata='+repr(payload)+"\nfor n,s in data.items():\n p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)\n")
        binary={n:base64.b64encode((ROOT/n).read_bytes()).decode() for n in studio.git(ROOT,'ls-files','static/marketplace').splitlines() if Path(n).suffix=='.webp'}
        execute('import pathlib,base64\ndata='+repr(binary)+"\nfor n,s in data.items():\n p=pathlib.Path('/tmp/source')/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(base64.b64decode(s))\n")
        print('Measuring actual PostgreSQL inbox and indexed conversation workload',flush=True)
        evidence['comparison']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_marketplace_inbox as b;print(json.dumps(b.run()))"))
        evidence['routes']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_marketplace_inbox as b;print(json.dumps(b.routes()))"))
        if args.diagnose:
            print(json.dumps(evidence['comparison'],indent=2),flush=True);print(json.dumps(evidence['routes'],indent=2),flush=True);return
        evidence['focused_tests']=execute("import sys,unittest,os;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];os.chdir('/tmp/source');r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['tests.test_marketplace_accounts','tests.test_marketplace_notifications','tests.test_marketplace_inbox_speed']));assert r.wasSuccessful() and not r.skipped;print('TESTS='+str(r.testsRun))")
        execute('''import os,signal,pathlib
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=os.getpid():
  try:
   if any(x in (p/'cmdline').read_bytes() for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
        print('Browser inbox readiness, last conversation and strict desktop/mobile parity',flush=True)
        evidence['browser']=json.loads(execute("import sys,json;sys.path[:0]=['/tmp/source','/tmp/source/scripts'];import benchmark_marketplace_inbox as b;print(json.dumps(b.browser()))",240))
        workloads=evidence['comparison']['workloads']
        full=workloads['100']['samples_ms']
        assert statistics.median(full['candidate']) < .8*statistics.median(full['baseline'])
        assert workloads['100']['queries']['baseline']==[103]*7
        assert workloads['100']['queries']['candidate']==[4]*7
        for count in ('0','1','10'):
            s=workloads[count]['samples_ms'];assert statistics.median(s['candidate']) < statistics.median(s['baseline'])+1
        evidence['baseline_samples_ms']=evidence['routes']['baseline']['inbox_ms']
        evidence['candidate_samples_ms']=evidence['routes']['candidate']['inbox_ms']
        assert statistics.median(evidence['candidate_samples_ms'])<statistics.median(evidence['baseline_samples_ms'])
        evidence.update(phase2_verified=True,functional_checks_passed=True,behaviour_preserved=True)
        print(json.dumps({k:v for k,v in evidence.items() if k not in ('policy','source_manifest','contracts','focused_tests')},indent=2),flush=True)
    finally:
        if runtime.container_id:
            try:
                frames=json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/inbox-speed-evidence').glob('*.png')}))",30,log_output=False))
                for name,data in frames.items():(out/name).write_bytes(base64.b64decode(data))
            except Exception:pass
        runtime.stop()
        (out/('diagnosis.json' if args.diagnose else 'acceptance.json')).write_text(json.dumps(evidence,indent=2))

if __name__=='__main__':main()
