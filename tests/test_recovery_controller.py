"""No remote, browser, credential or customer workflow is used."""
import json
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest
import requests

import recovery_signals as signals
from scripts.studio import recovery_fix as ctl
from tests.test_auto_editions_header import database, discovery_store, pglite_database, store


def test_staged_edit_receipt_reaches_monitor_as_a_hold(store):
    queue, sql = store
    root = Path(__file__).resolve().parents[1]
    for name in ('20261117110000_product_upload_staff_queue.sql', '20261117150000_morning_design_queue.sql'):
        sql.execute((root/'migrations'/name).read_text(encoding='utf8'))
    key = str(uuid4())
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())")
    sql.execute("INSERT INTO product_upload_desktop(actor_id,token_hash,seen_at) VALUES('fixture','fixture',now())")
    sql.execute("UPDATE morning_design_control SET enabled=true")
    sql.execute("""INSERT INTO morning_design_jobs(id,edition_date,section,title,prompt,stage,message)
                   VALUES(%s,now(),'edit','fixture','SC_REVIEW_EDIT_V1 SC_REVIEW_EXPORT_V1',5,'Edit saved.')""",(key,))
    sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",
                ('design_delivery_upload:'+key,json.dumps(dict(edit_hold=True, receipt=dict(rev='one'),
                                                               metadata=dict(rev='two')))))
    raw = signals.desktop(queue.connect,'design',[key])['jobs'][0]
    assert raw['edit_hold'] and not raw['can_recover']
    row = signals.checkpoint('design', raw)
    assert row['state'] == 'review' and row['staged_edit_hold'] and not row['recoverable']
    assert 'Staged edit held for final revision verification' in row['evidence']


def test_release_can_survive_wording_change_but_never_unlocks_retry(store, monkeypatch):
    import recovery_companion as server
    queue, sql = store
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())")
    feeds = {key:dict(enabled=True, online=True, jobs=[]) for key in signals.LANES}
    row = dict(id=str(uuid4()), updated_at='2026-12-18T00:00:00+00:00', state='running',
               stage=5, percent=93, dispatch_id=str(uuid4()), detail='Preparing Photoshop')
    feeds['upload']['jobs'] = [signals.checkpoint('upload', row)]
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    server.tick(queue.connect, dict(ready=True), 1, 1)
    claim = server.tick(queue.connect, dict(ready=True), 2, 602)['dispatch']
    assert claim['reason'] == 'No progress'
    check = dict(check=claim['incident'])
    feeds['upload']['jobs'] = [signals.checkpoint('upload',dict(row, detail='Preparing conversation'))]
    gate = server.tick(queue.connect,check,3,603)
    assert gate['release_allowed'] and not gate['allowed'] and not gate['dispatch']
    for stamp, changes in enumerate([dict(percent=94),dict(attempts=1),dict(stage=4),
                                     dict(detail='Manual review'),dict(dispatch_id=str(uuid4()))],4):
        feeds['upload']['jobs'] = [signals.checkpoint('upload',dict(row, **changes))]
        assert not server.tick(queue.connect,check,stamp,stamp+600)['release_allowed']


def test_hold_replaces_stale_failure_without_replaying_delivery():
    raw = dict(id=str(uuid4()), updated_at='2026-12-18T00:00:00+00:00', state='failed',
               stage=5, can_recover=True, detail='403,525 bytes, HTTP 503')
    failed = signals.checkpoint('design', raw)
    assert failed['terms'] == ['503']
    held = signals.checkpoint('design', dict(raw, edit_hold=True))
    assert not held['recoverable'] and held['state'] == 'review'
    state = dict(started=1)
    def observe(row, now):
        signals.observe(state, {'design':dict(enabled=True, online=True, jobs=[row])}, now)
        return signals.candidate(state, now)
    w = observe(failed, 1)
    w.update(status='Needs attention', sent=failed, message='Stopped: HTTPError')
    assert observe(held, 2) is None and w['held'] and w['status'] == 'Needs human review'
    assert observe(held, 300) is None
    assert observe(dict(failed, updated='2026-12-18T00:20:00+00:00'), 400)['incident'] != w['incident']


def test_staged_hold_is_idle_but_pending_browser_approval_and_transfers_are_busy():
    from recovery_companion import browser_idle
    feeds = {name:dict(jobs=[]) for name in signals.LANES}
    feeds['design']['jobs'] = [dict(state='review', staged_edit_hold=True)]
    assert browser_idle(feeds)
    for state in ('review', 'waiting', 'running'):
        feeds['upload']['jobs'] = [dict(state=state)]
        assert not browser_idle(feeds)
    feeds['upload'] = dict(unavailable=True)
    assert not browser_idle(feeds)


def test_clean_cli_environment_keeps_user_but_not_parent_handles(monkeypatch):
    monkeypatch.setenv('CODEX_APP_RUNTIME_CLI_PATH', 'unavailable')
    monkeypatch.setenv('CODEX_THREAD_ID', 'parent')
    monkeypatch.setenv('USERPROFILE', 'fixture')
    env = ctl.codex_environment()
    assert env['USERPROFILE'] == 'fixture'
    assert 'CODEX_APP_RUNTIME_CLI_PATH' not in env and 'CODEX_THREAD_ID' not in env


def failure(code):
    response = requests.Response()
    response.status_code = code
    return requests.HTTPError(response=response)


@pytest.mark.parametrize('code', [408, 409, 429, 500, 502, 503, 504, None])
def test_only_gate_retries_transient_conflict(monkeypatch, code):
    seen = []
    def post(body):
        seen.append(body)
        if len(seen) == 1:
            raise failure(code) if code else requests.Timeout()
        return dict(allowed=False)
    monkeypatch.setattr(ctl, '_post', post)
    monkeypatch.setattr(ctl.time, 'sleep', lambda _: None)
    assert not ctl.poll(check='fixture')['allowed'] and len(seen) == 2
    for payload in [dict(ready=True), dict(result={'incident':'fixture'})]:
        seen.clear()
        with pytest.raises(requests.RequestException):
            ctl.poll(**payload)
        assert len(seen) == 1


@pytest.mark.parametrize('code,expected', [(403, 1), (409, 5)])
def test_gate_stops_after_bounded_attempts(monkeypatch, code, expected):
    calls = []
    def post(body):
        calls.append(body)
        raise failure(code)
    monkeypatch.setattr(ctl, '_post', post)
    monkeypatch.setattr(ctl.time, 'sleep', lambda _: None)
    with pytest.raises(requests.HTTPError):
        ctl.poll(check='id')
    assert len(calls) == expected


@pytest.mark.parametrize('accepted', [False, True])
def test_gate_conflict_and_uncertain_push_require_live_receipt(tmp_path, monkeypatch, accepted):
    remote, calls, checks = ['old'], [], []
    def git(cmd, *args):
        if cmd == 'ls-remote':
            return remote[0] + ' refs/heads/main'
        assert (cmd, args) == ('push', ('origin', 'new:refs/heads/main'))
        calls.append(cmd)
        if accepted or len(calls) == 2:
            remote[0] = 'new'
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, 120)
    def post(body):
        assert body == {'check':'fixture'}
        checks.append(body)
        if len(checks) == 1:
            raise failure(409)
        return dict(allowed=True, revision=remote[0])
    monkeypatch.setattr(ctl.time, 'sleep', lambda _: None)
    monkeypatch.setattr(ctl, '_post', post)
    ctl.publish_checked(git, 'old', 'new', 'fixture', tmp_path)
    assert len(calls) == (1 if accepted else 2)
    assert json.loads((tmp_path/'release.json').read_text())['status'] == 'live'


@pytest.mark.parametrize('remote,allowed,revision', [('other', True, 'old'), ('old', False, 'old'),
                                                      ('old', True, 'other')])
def test_changed_gate_cannot_push(tmp_path, monkeypatch, remote, allowed, revision):
    def git(cmd, *args):
        assert cmd == 'ls-remote'
        return remote
    monkeypatch.setattr(ctl, 'poll', lambda **_:dict(allowed=allowed, revision=revision))
    with pytest.raises(ValueError):
        ctl.publish_checked(git, 'old', 'new', 'fixture', tmp_path)


def test_real_git_fast_forward_and_delayed_live_confirmation(tmp_path, monkeypatch):
    remote = tmp_path/'offline.git'
    subprocess.run(['git','init','--bare',str(remote)], check=True)
    repo = tmp_path/'fixture'
    subprocess.run(['git','init','-b','main',str(repo)], check=True)
    git = lambda *args: ctl.run(repo, 'git', *args)
    git('config','user.name','Offline Test')
    git('config','user.email','fixture@example.invalid')
    git('config','commit.gpgsign','false')
    git('remote','add','origin',str(remote))
    git('commit','--allow-empty','-m','base')
    git('push','origin','HEAD:refs/heads/main')
    base = git('rev-parse','HEAD')
    git('commit','--allow-empty','-m','isolated fix')
    commit = git('rev-parse','HEAD')
    responses = iter([failure(409), base, base, commit])
    def post(body):
        assert body == {'check':'fixture'}
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return dict(allowed=True, revision=response)
    monkeypatch.setattr(ctl.time, 'sleep', lambda _: None)
    monkeypatch.setattr(ctl, '_post', post)
    ctl.publish_checked(git,base,commit,'fixture',tmp_path)
    assert git('ls-remote','origin','refs/heads/main').split()[0] == commit
    assert json.loads((tmp_path/'release.json').read_text())['status'] == 'live'


def test_split_worker_rejects_ambiguous_or_changed_context():
    base = 'one\ntwo\nthree\n'
    for version in (base+base, 'other\ntwo\nthree\n'):
        with pytest.raises(ValueError):
            ctl.apply_edge_hunks(base, base.replace('two','updated'), version)


@pytest.mark.parametrize('fail', [False, True])
def test_reload_updates_only_active_worker_and_preserves_adaptations(tmp_path, monkeypatch, fail):
    extension = tmp_path/'edge'
    source = tmp_path/'windows-upload-companion'
    folder = tmp_path/'incident'
    for path in extension, source, folder:
        path.mkdir()
    monkeypatch.setattr(ctl, 'EDGE', extension)
    (extension/'manifest.json').write_text(json.dumps(dict(name='Sports Cave Companion',
        version='1.7.120', background={'service_worker':'split-background.js'})))
    (source/'design-queue.js').write_text('const test = 2;\n')
    (extension/'design-queue.js').write_text('unused')
    target = extension/'group-design-queue.js'
    original = b'// split only\r\nconst test = 1;\r\n'
    target.write_bytes(original)
    monkeypatch.setattr(ctl.subprocess, 'check_output', lambda *a, **k:b'const test = 1;\n')
    monkeypatch.setattr(ctl.time, 'sleep', lambda _: None)
    gates = iter([False, True, True])
    monkeypatch.setattr(ctl, 'poll', lambda **_:dict(idle=next(gates), allowed=True, revision='live'))
    calls = []
    def run(root, cmd, *args, **kwargs):
        if cmd == 'git':
            return 'live' if args[0] == 'rev-parse' else ''
        if cmd == 'powershell.exe':
            if args[-1] == '-CheckOnly':
                assert target.read_bytes() == original
                calls.append('preflight')
                return
            calls.append(cmd)
            assert target.read_bytes() == original.replace(b'1;', b'2;')
            if fail:
                raise RuntimeError('failed')
        else:
            assert cmd == 'node'
    monkeypatch.setattr(ctl, 'run', run)
    def reload():
        ctl.reload_edge(tmp_path, 'base', ['windows-upload-companion/design-queue.js'], folder, 'test', 'live')
    if fail:
        with pytest.raises(RuntimeError):
            reload()
    else:
        reload()
    assert target.read_bytes() == (original if fail else original.replace(b'1;', b'2;'))
    assert (extension/'design-queue.js').read_text() == 'unused'
    assert calls == ['preflight', 'powershell.exe']
    assert (folder/'edge.json').exists() != fail
