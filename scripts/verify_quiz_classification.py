"""Exact-candidate quiz acceptance inside the reviewed, network-isolated Preview."""
import argparse,json,sys,subprocess,base64
from pathlib import Path
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--id',required=True);parser.add_argument('--owner',required=True);parser.add_argument('--baseline',required=True)
args=parser.parse_args()
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts/studio'),str(ROOT)]
import preview_runtime,studio
runtime=preview_runtime.Preview(studio.DEFAULT_HOME,args.id,args.owner)
f=ROOT/'output/daily-speed';f.mkdir(parents=True,exist_ok=True)
evidence={'commit':studio.git(ROOT,'rev-parse','HEAD'),'base':args.baseline,'purpose':'performance','phase2_verified':False,'functional_checks_passed':False}
def execute(script,timeout=180):
 cp=subprocess.run(['docker','--context',runtime.docker_context,'exec','-i',runtime.container_id,'python','-B','-'],input=script.encode(),capture_output=True,timeout=timeout,**studio.quiet_process())
 (f/'acceptance-running.log').write_bytes(cp.stdout+cp.stderr) # Local synthetic evidence only
 if cp.returncode:raise RuntimeError((cp.stdout+cp.stderr).decode(errors='replace')[-5000:])
 return cp.stdout.decode()
try:
 runtime.start();evidence['policy']=runtime.evidence;evidence['source_manifest']=runtime.manifest
 evidence['contracts']=execute((ROOT/'scripts/speed_preview_contract.py').read_text(encoding='utf-8'))
 paths=['scripts/benchmark_quiz_classification.py','tests/test_product_quiz.py','tests/test_quiz_classification_speed.py','tests/test_quiz_key_reuse.py','tests/crm_db_fixture.py','product_quiz_worker.py']
 paths+=studio.git(ROOT,'ls-files','static/product-quiz').splitlines()
 payload={p:(ROOT/p).read_text(encoding='utf-8-sig') for p in paths};payload['tests/__init__.py']=''
 payload['quiz_baseline.py']=studio.git(ROOT,'show',args.baseline+':product_quiz.py')
 payload['quiz_publish_baseline.py']=studio.git(ROOT,'show',args.baseline+':product_quiz_publish.py')
 execute('import json,pathlib\ndata='+repr(payload)+'\nfor n,s in data.items():\n p=pathlib.Path("/tmp/source")/n;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(s)\n')
 print('Running quiz functional contracts',flush=True)
 evidence['focused_tests']=execute('''import sys,os,unittest,psycopg
sys.path.insert(0,'/tmp/source')
os.environ['CRM_TEST_POSTGRES']='1'
from psycopg.rows import dict_row
import tests.crm_db_fixture as fixture
fixture.connect=lambda:psycopg.connect('postgresql://studio@127.0.0.1:55432/studio?sslmode=disable',row_factory=dict_row)
with fixture.connect() as db:db.execute("CREATE TABLE IF NOT EXISTS crm_runtime_state(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())")
suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(n) for n in ['tests.test_product_quiz','tests.test_quiz_classification_speed','tests.test_quiz_key_reuse'])
r=unittest.TextTestRunner(verbosity=2).run(suite)
assert r.wasSuccessful() and not r.skipped
print('QUIZ_TESTS='+str(r.testsRun))
''')
 print('Running seven paired populated comparisons',flush=True)
 benchmark=execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_quiz_classification as b
r=b.run('/tmp/source/quiz_baseline.py')
from pathlib import Path
Path('/tmp/quiz-comparison.json').write_text(json.dumps(r))
print(json.dumps({k:v for k,v in r.items() if k!='products'}))
''',240)
 evidence['comparison']=json.loads(benchmark)
 (f/'comparison.json').write_text(json.dumps(evidence['comparison'],indent=2))
 print('Running populated storefront browser checks',flush=True)
 # Retire only this preview container's idle OS browser to stay within its PID limit.
 execute('''import os,signal,pathlib
me=os.getpid()
for p in pathlib.Path('/proc').iterdir():
 if p.name.isdigit() and int(p.name)!=me:
  try:
   command=(p/'cmdline').read_bytes()
   if any(x in command for x in (b'import controller',b'streamlit',b'chrome',b'playwright/driver')):os.kill(int(p.name),signal.SIGTERM)
  except (ProcessLookupError,FileNotFoundError):pass
''')
 evidence['visual_parity']=json.loads(execute('''import sys,json
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import benchmark_quiz_classification as b
original,p=b.modules('/tmp/source/quiz_baseline.py')
original=original.compile_catalogue(b.catalogue(),{},{} )[0]
candidate=p.compile_catalogue(b.catalogue(),{},{} )[0]
print(json.dumps(b.browser(original,candidate)))
''',120))
 encoded=json.loads(execute("import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() for p in pathlib.Path('/tmp/quiz-evidence').glob('*.png')}))"))
 for n,v in encoded.items():(f/n).write_bytes(base64.b64decode(v))
 evidence['baseline_samples_ms']=evidence['comparison']['timings']['500']['baseline'];evidence['candidate_samples_ms']=evidence['comparison']['timings']['500']['candidate']
 import statistics
 assert statistics.median(evidence['candidate_samples_ms']) < .75*statistics.median(evidence['baseline_samples_ms'])
 for count in ('0','1','10'):
  samples=evidence['comparison']['timings'][count]
  assert statistics.median(samples['candidate']) < statistics.median(samples['baseline'])+1
 evidence['phase2_verified']=True;evidence['functional_checks_passed']=True;evidence['behaviour_preserved']=True
 print(json.dumps({k:v for k,v in evidence.items() if k not in ('policy','contracts','comparison','focused_tests')},indent=2),flush=True)
finally:
 runtime.stop();(f/'acceptance.json').write_text(json.dumps(evidence,indent=2))
