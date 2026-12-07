"""Reproduce the local Orders performance gate using synthetic fixtures only."""
import argparse
import hashlib
import json
import os
import re
import site
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PYTHON=[
    'test_orders_performance_acceptance.py','test_orders_performance_report.py',
    'test_orders_prodigi_grid.py','test_orders_feed.py','test_orders_database_pagination.py',
    'test_orders_pagination.py','test_orders_lightweight.py','test_orders_lightweight_frames.py',
    'test_orders_bounded_reader.py','test_orders_compact.py','test_orders_customer_hold.py',
    'test_orders_row_deduplication.py','test_certificate_frame_fulfilment.py',
]
NODE=['test_orders_navigation.cjs','test_orders_pagination.cjs','test_orders_lightweight.cjs',
    'test_orders_live_feed.cjs','test_orders_row_patching.cjs','test_orders_grid_ui.cjs']
BASELINE_EXCLUSION='tests/test_orders_row_deduplication.py::OrdersCanonicalRowIdentityTests::test_selection_and_actions_retain_the_exact_canonical_line'


def child_environment(root,pglite,runtime):
    runtime.mkdir(parents=True,exist_ok=True)
    # Keep Windows' checksum-named cache files below MAX_PATH even when the
    # task checkout and requested evidence path are long. This holds only
    # disposable synthetic test files; account home remains isolated below.
    scratch=Path(tempfile.gettempdir())/'sc-orders-qa'
    scratch.mkdir(parents=True,exist_ok=True)
    keys=('PATH','SYSTEMROOT','WINDIR','SYSTEMDRIVE','COMSPEC','PATHEXT','NUMBER_OF_PROCESSORS')
    env={k:v for k,v in os.environ.items() if k.upper() in keys}
    # Retain installed dependency directories without retaining the user's home
    # or provider environment. Windows installs pytest in the user site here.
    dependencies=[p for p in [*site.getsitepackages(),site.getusersitepackages()]
        if Path(p).name.lower()=='site-packages' and Path(p).is_dir()]
    env.update(HOME=str(runtime),USERPROFILE=str(runtime),TEMP=str(scratch),TMP=str(scratch),
        PYTHONPATH=os.pathsep.join((str(root),str(root/'tests'),*dependencies)),PYTHONUTF8='1',
        PYTHONDONTWRITEBYTECODE='1',AUTO_EDITIONS_TEST_PGLITE=str(pglite))
    return env


def snapshot(root):
    def git(*args):return subprocess.check_output(['git',*args],cwd=root,text=True,stderr=subprocess.DEVNULL).strip()
    names=set(git('diff','--name-only','HEAD').splitlines())|set(git('ls-files','--others','--exclude-standard').splitlines())
    return dict(commit=git('rev-parse','HEAD'),branch=git('branch','--show-current'),
        changed_files={n:hashlib.sha256((root/n).read_bytes()).hexdigest() if (root/n).is_file() else 'deleted' for n in sorted(names) if n})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pglite',type=Path,default=os.getenv('AUTO_EDITIONS_TEST_PGLITE',''))
    parser.add_argument('--evidence',type=Path,required=True)
    args=parser.parse_args();root=Path(__file__).resolve().parents[1]
    pglite=Path(args.pglite).resolve()
    if not pglite.is_file():parser.error('Provide the installed disposable PGlite dist/index.js; database tests may not be skipped.')
    if any((root/p).exists() for p in ('.env','.streamlit/secrets.toml')):
        parser.error('Local provider configuration is present. Use a credential-free task checkout.')
    out=args.evidence.resolve();out.mkdir(parents=True,exist_ok=True)
    env=child_environment(root,pglite,out/'runtime-home');before=snapshot(root)
    commands={
        'python':[sys.executable,'-B','-m','pytest',*[str(root/'tests'/name) for name in PYTHON],
            '--deselect='+BASELINE_EXCLUSION,'-q','-s','--tb=short'],
        'node':['node','--test',*[str(root/'tests'/name) for name in NODE]],
        'topology':[sys.executable,'-B',str(root/'scripts/validate_render_topology.py')],
    }
    report=dict(scope='Offline synthetic local acceptance; no app preview or deployment',snapshot=before,
        baseline_exclusions={BASELINE_EXCLUSION:'File-link expectation fails identically on untouched approved base; evidence .local/phase4-evidence/legacy-canonical-baseline.log'},
        suites={},release_approved=False)
    for name,command in commands.items():
        began=time.monotonic()
        try:
            run=subprocess.run(command,cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=900)
            output=run.stdout+'\n'+run.stderr;code=run.returncode
        except subprocess.TimeoutExpired as error:
            def decode(value):return value.decode('utf-8','replace') if isinstance(value,bytes) else value or ''
            output=decode(error.stdout)+decode(error.stderr)+'\nLocal gate exceeded 900 seconds.';code=124
        (out/(name+'.log')).write_text(output,encoding='utf-8')
        skipped=bool(re.search(r'\b[1-9]\d* skipped\b',output))
        report['suites'][name]=dict(exit_code=code,skipped=skipped,elapsed_s=round(time.monotonic()-began,2))
        print(name+': '+json.dumps(report['suites'][name]),flush=True)
    report['snapshot_unchanged']=snapshot(root)==before
    report['passed']=report['snapshot_unchanged'] and all(r['exit_code']==0 and not r['skipped'] for r in report['suites'].values())
    (out/'gate.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Evidence: '+str(out/'gate.json'),flush=True)
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
