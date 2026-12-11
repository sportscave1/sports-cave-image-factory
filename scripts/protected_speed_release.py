"""Installed entry point for unattended Speed releases, including older worktrees.

Always load protection from freshly fetched GitHub main, before executing the
candidate's existing exact-commit release helper. No bypass/approval switch.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import types

ORIGINS = {'https://github.com/sportscave1/sports-cave-image-factory',
           'https://github.com/sportscave1/sports-cave-image-factory.git',
           'git@github.com:sportscave1/sports-cave-image-factory.git',
           'ssh://git@github.com/sportscave1/sports-cave-image-factory.git'}


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, stderr=subprocess.PIPE)


def preflight(root, base):
    if any(git(root, *args).decode().strip() not in ORIGINS for args in (
            ('remote', 'get-url', 'origin'), ('remote', 'get-url', '--push', 'origin'))):
        raise ValueError('Unexpected release origin.')
    if git(root, 'status', '--porcelain').strip():
        raise ValueError('Commit the focused tested candidate first.')
    git(root, 'fetch', 'origin', 'refs/heads/main:refs/remotes/origin/main')
    if git(root, 'rev-parse', 'origin/main').decode().strip() != base:
        raise ValueError('Current main advanced. Reconcile and retest before releasing.')
    head = git(root, 'rev-parse', 'HEAD').decode().strip()
    guard = types.ModuleType('trusted_speed_workflow_guard')
    source = git(root, 'show', base + ':scripts/speed_workflow_guard.py')
    exec(compile(source, 'current-main:speed_workflow_guard.py', 'exec'), guard.__dict__)
    if guard.SPEED_TRAILER not in git(root, 'show', '-s', '--format=%B', head).decode():
        raise ValueError('Automatic Speed candidate requires Speed-Optimisation: true trailer.')
    return guard.check(root, base, head)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--base', required=True)
    args, forwarded = parser.parse_known_args()
    root = args.repo.resolve()
    preflight(root, args.base)
    # The standard helper still owns Studio identity, offline validation,
    # current-main fencing and non-force exact-SHA publication.
    subprocess.run([sys.executable, '-B', str(root / 'scripts/speed_release.py'),
                    '--base', args.base, *forwarded], cwd=root, check=True)


if __name__ == '__main__':
    main()
