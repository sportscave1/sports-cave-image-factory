"""Fail closed when automatic Speed work touches upload/Companion behaviour.

Use both Git trees: deleting/renaming an old dependency or importing a new one
must not escape protection. No evidence boolean or CLI override unlocks it.
An owner-requested functional repair uses the ordinary reviewed release path.
"""
import argparse
import ast
from fnmatch import fnmatchcase
import json
import re
import subprocess


PROTECTED = ('product_upload*', 'mockup*', 'morning_design*', 'design_review*',
             'design_studio*', 'design_publish*', 'image_factory.py',
             'sports_cave_prompt*', 'sports_cave_physical*', 'windows-upload-companion/*',
             'desktop_helper/*', 'desktop_helper_macos/*', 'windows-screen-recorder/*',
             'scripts/*companion*',
             'design_studio_prompts/*', 'components/*', 'assets/*', 'static/*',
             'templates/*', '*.css', 'scripts/speed_release.py',
             'scripts/speed_workflow_guard.py', '.github/workflows/speed-workflow-protection.yml',
             'scripts/protected_speed_release.py',
             'requirements*.txt', 'pyproject.toml', '*lock*', 'render.yaml',
             'migrations/*', 'supabase/migrations/*', 'config/*')
SPEED_TRAILER = 'Speed-Optimisation: true'


def git(root, *args, data=None):
    result = subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, check=True)
    return result.stdout


def tree(root, revision):
    paths = git(root, 'ls-tree', '-r', '--name-only', revision).decode().splitlines()
    python = [p for p in paths if p.endswith('.py') and not p.startswith('tests/')]
    request = ''.join(f'{revision}:{p}\n' for p in python).encode()
    raw = git(root, 'cat-file', '--batch', data=request)
    sources, offset = {}, 0
    for path in python:
        end = raw.index(b'\n', offset)
        size = int(raw[offset:end].split()[-1])
        offset = end + 1
        sources[path] = raw[offset:offset + size]
        offset += size + 1
    return paths, sources


def protected_dependencies(paths, sources):
    protected = {p for p in paths if any(fnmatchcase(p, rule) for rule in PROTECTED)}
    modules = {p[:-3].replace('/', '.'): p for p in sources}
    modules.update({p[:-12].replace('/', '.'): p for p in sources if p.endswith('/__init__.py')})
    pending = list(protected & sources.keys())
    visited = set()
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        visited.add(path)
        syntax = ast.parse(sources[path], filename=path)
        package = path.rsplit('/', 1)[0].replace('/', '.') if '/' in path else ''
        names = set()
        for node in ast.walk(syntax):
            if isinstance(node, ast.Import):
                names.update(item.name for item in node.names)
            elif isinstance(node, ast.ImportFrom):
                prefix = node.module or ''
                if node.level:
                    parent = package.split('.')[:len(package.split('.')) - node.level + 1]
                    prefix = '.'.join([*parent, prefix]).strip('.')
                names.add(prefix)
                names.update(prefix + '.' + item.name for item in node.names)
            elif (isinstance(node, ast.Call) and node.args and
                  isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and
                  (isinstance(node.func, ast.Name) and node.func.id == '__import__' or
                   isinstance(node.func, ast.Attribute) and node.func.attr == 'import_module')):
                names.add(node.args[0].value)
        for name in names:
            # Importing a.b executes a/__init__.py as well as a/b.py.
            for end in range(1, len(name.split('.')) + 1):
                dependency = modules.get('.'.join(name.split('.')[:end]))
                if dependency:
                    protected.add(dependency)
                    pending.append(dependency)
    return protected


def check(root, base, head):
    for revision in (base, head):
        if not re.fullmatch(r'[0-9a-f]{40}', revision):
            raise ValueError('Protection requires exact base and candidate commits.')
    changed = set(git(root, 'diff', '--no-renames', '--name-only', base, head).decode().splitlines())
    protected = set()
    for revision in (base, head):
        paths, sources = tree(root, revision)
        protected.update(protected_dependencies(paths, sources))
    # Also cover brand-new protected paths, including non-Python configuration.
    blocked = sorted(p for p in changed if p in protected or any(fnmatchcase(p, rule) for rule in PROTECTED))
    if blocked:
        raise ValueError('Automatic Speed release refused: protected upload/Companion code or shared dependency changed: '
                         + ', '.join(blocked) + '. Use a separately authorised functional repair task.')
    return dict(base=base, commit=head, changed=sorted(changed), protected_files=len(protected), passed=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--root', default='.')
    parser.add_argument('--if-speed', action='store_true')
    parser.add_argument('--branch', default='')
    args = parser.parse_args()
    messages = git(args.root, 'log', '--format=%B', f'{args.base}..{args.head}').decode()
    speed = (SPEED_TRAILER in messages or bool(re.match(
        r'codex/task/core-(?:daily-)?speed[-/]', args.branch)))
    if args.if_speed and not speed:
        print(json.dumps(dict(automatic_speed=False, checked=False)))
        return
    print(json.dumps(check(args.root, args.base, args.head)))


if __name__ == '__main__':
    main()
