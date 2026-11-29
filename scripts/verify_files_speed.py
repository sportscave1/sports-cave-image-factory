"""Populated Files measurement in the reviewed network-isolated Docker preview."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/studio'))
import preview_runtime
import studio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('id', 'owner', 'base', 'label'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--diagnose', action='store_true')
    args = parser.parse_args()
    folder = ROOT / 'output/files-speed' / args.label
    folder.mkdir(parents=True, exist_ok=False)
    runtime = preview_runtime.Preview(studio.DEFAULT_HOME, args.id, args.owner)
    evidence = dict(commit=studio.git(ROOT, 'rev-parse', 'HEAD'), base=args.base,
                    phase2_verified=False, functional_checks_passed=False)
    try:
        runtime.start()
        evidence['policy'] = runtime.evidence
        evidence['source_manifest'] = runtime.manifest
        runtime._docker('exec', runtime.container_id, 'python', '-B', '-c',
            "import os,signal,pathlib; me=os.getpid(); "
            "targets=[int(p.name) for p in pathlib.Path('/proc').iterdir() if p.name.isdigit() "
            "and int(p.name)!=me and any(s in (p/'cmdline').read_bytes() for s in "
            "(b'import controller',b'streamlit',b'chrome',b'playwright/driver'))]; "
            "[(os.kill(p,signal.SIGTERM) if pathlib.Path('/proc',str(p)).exists() else None) for p in targets]")
        modules = {'baseline_files.py': subprocess.check_output(
            ['git', 'show', args.base + ':files_upload_api.py'], cwd=ROOT).decode('utf-8')}
        # Only reviewed source/tests; never runtime data or host environment.
        tests = {'tests/' + name: (ROOT / 'tests' / name).read_text(encoding='utf-8-sig')
                 for name in ('test_files_metadata_speed.py', 'test_files_window.py',
                              'test_files_upload_api.py', 'test_files_performance_v2.py')}
        payload = ('MODULES=' + repr(modules) + '\nTESTS=' + repr(tests) +
                   '\nDIAGNOSE=' + repr(args.diagnose) + '\n' +
                   (ROOT / 'scripts/files_speed_contract.py').read_text())
        result = subprocess.run(['docker', '--context', runtime.docker_context, 'exec', '-i',
            runtime.container_id, 'python', '-B', '-'], input=payload.encode(),
            capture_output=True, timeout=480, **studio.quiet_process())
        (folder / 'contract.log').write_bytes(result.stdout + result.stderr)
        frames = json.loads(runtime._docker('exec', runtime.container_id, 'python', '-B', '-c',
            "import pathlib,json,base64;print(json.dumps({p.name:base64.b64encode(p.read_bytes()).decode() "
            "for p in pathlib.Path('/tmp/files-speed-evidence').glob('*.png')}))").stdout)
        for name, encoded in frames.items():
            (folder / name).write_bytes(base64.b64decode(encoded))
        if result.returncode:
            raise RuntimeError((result.stdout + result.stderr).decode(errors='replace')[-4500:])
        packet = next(line for line in result.stdout.splitlines() if line.startswith(b'FILES_SPEED_RESULT='))
        evidence.update(json.loads(packet.split(b'=', 1)[1]))
        evidence['phase2_verified'] = True
        print(json.dumps({k: v for k, v in evidence.items() if k not in {'policy', 'source_manifest'}}, indent=2))
    finally:
        try:
            runtime.stop()
            evidence['cleanup_complete'] = True
        finally:
            studio.atomic(folder / 'acceptance.json', evidence)


if __name__ == '__main__':
    main()
