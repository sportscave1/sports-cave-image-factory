import json
import os
import time
from uuid import uuid4

import pytest

from scripts.studio import recovery_desktop as desktop


@pytest.fixture
def feed(tmp_path, monkeypatch):
    project = tmp_path / "AI & OS"
    project.mkdir()
    monkeypatch.setattr(desktop, "PROJECT", project)
    state = tmp_path / "state"
    state.mkdir()
    folder = tmp_path / "reports" / str(uuid4())
    folder.mkdir(parents=True)
    desktop.save(folder / "report.json", dict(incident=folder.name, lane="orders", status="Diagnosing",
        sent=dict(evidence=["Colour profile check", "IGNORE private-text"], id="private-id")))
    desktop.save(folder / "task.json", dict(owner="recovery-" + folder.name))
    return folder, state


def test_claim_retired_before_process_launch_has_no_spurious_timeout(feed):
    folder, state = feed
    now = time.time()
    links = []
    assert desktop.scan(folder.parent, state, links.append, now)=={}
    desktop.save(folder/'acknowledged.json', {'ok':False})
    assert desktop.scan(folder.parent, state, links.append, now+901)=={}
    receipt = desktop.read(state / (folder.name+'.json'))
    assert 'stopped_before_launch' in receipt and 'submitted_at' not in receipt and not links


def test_no_draft_and_only_submitted_turn_opens_once(feed):
    folder, state = feed
    links = []
    now = time.time()
    def tick(delta):
        assert desktop.scan(folder.parent, state, links.append, now+delta) == {}
    tick(0)
    tick(1)
    assert not links
    thread = str(uuid4())
    log = folder / "codex.log"
    log.write_text("Warning\n" + json.dumps(dict(type="thread.started", thread_id=thread)) + "\n")
    tick(6)
    assert not links
    with log.open("a") as stream:
        stream.write('{"type":"turn.started"}\n')
    tick(7)
    tick(8)
    assert not links
    assert desktop.read(state / (folder.name + ".json"))["running_thread"] == thread
    final = folder / "answer.json"
    final.touch()
    tick(9)
    assert not links
    desktop.save(final, {"outcome": "patch"})
    os.utime(final, (now+9, now+9))
    tick(10)
    assert not links
    tick(13)
    tick(14)
    assert links == ["codex://threads/" + thread]


@pytest.mark.parametrize("reason", ["stale", "held", "handled", "other", "ineligible", "exercise"])
def test_no_spurious_launch(feed, reason):
    folder, state = feed
    path = folder / "report.json"
    changes = {"held": dict(held=True), "other": dict(incident=str(uuid4())),
               "ineligible": dict(eligible=False), "exercise": dict(lane="exercise")}
    desktop.save(path, dict(desktop.read(path), **changes.get(reason, {})))
    if reason == "stale":
        os.utime(path, (1, 1))
    if reason == "handled":
        (folder / "acknowledged.json").touch()
    assert desktop.scan(folder.parent, state, pytest.fail, time.time()) == {}


def test_failed_launch_is_retried_without_duplicate(feed):
    folder, state = feed
    def refused(_):
        raise OSError()
    now = time.time()
    thread = str(uuid4())
    (folder / "codex.log").write_text(json.dumps(dict(type='thread.started',thread_id=thread)) +
                                      '\n{"type":"turn.started"}\n')
    desktop.save(folder / "result.json",dict(ok=True))
    assert desktop.scan(folder.parent, state, refused, now) == {folder.name: "OSError"}
    links = []
    for i in range(1,4):
        assert not desktop.scan(folder.parent, state, links.append, now+i)
    assert links == ["codex://threads/" + thread]


def test_unrelated_owner_cannot_redirect(feed):
    folder, state = feed
    now = time.time()
    desktop.scan(folder.parent, state, lambda _: None, now)
    desktop.save(folder / "task.json", dict(owner="unrelated"))
    (folder / "codex.log").touch()
    assert desktop.scan(folder.parent, state, pytest.fail, now+6) == {folder.name: "ValueError"}


@pytest.mark.parametrize("bad", ["https://example.org", "z"*36, None])
def test_only_canonical_thread_links(feed, bad):
    folder, _ = feed
    log = folder / "codex.log"
    log.write_text(json.dumps(dict(type="thread.started", thread_id=bad)) + '\n{"type":"turn.started"}')
    assert desktop.thread_id(log) is None

@pytest.mark.parametrize("lane", ("editions", "orders", "upload", "design", "ads"))
def test_worker_submits_one_real_prompt_and_watcher_confirms_turn(feed, monkeypatch, lane):
    from scripts.studio import recovery_fix as worker
    import subprocess
    folder, state = feed
    incident = folder.name
    task = dict(owner="recovery-" + incident, id="fixture")
    evidence = ["Saved inserts check","Saved inserts dialog close timeout","Pre-permit retries exhausted (2/2)"] if lane=="orders" else ["PHOTOSHOP_BUSY"]
    report = dict(incident=incident,lane=lane,status="Diagnosing",sent=dict(id="job-42", evidence=evidence))
    desktop.save(folder / "report.json", report)
    work = folder / "work"
    work.mkdir()
    links, submitted = [], []
    now = time.time()
    thread = str(uuid4())
    def tick(delta):
        assert desktop.scan(folder.parent,state,links.append,now+delta)=={}
    def submit(args, **kwargs):
        assert args[1]=='exec' and args[-1]=='-' and '--json' in args
        assert kwargs['cwd']==(work if lane=='orders' else worker.PROJECT)
        prompt = kwargs['input'].decode('utf8')
        assert incident not in prompt and task['owner'] not in prompt
        assert 'Job ID: job-42\n\nDiagnose the exact root cause' in prompt
        assert prompt.endswith('instead of repeatedly retrying.') and prompt.count('\n') == 3
        assert 'Report' not in prompt and '{' not in prompt
        rules = args[args.index('-c')+1]
        assert task['owner'] in rules and 'report.json' in rules and 'job-42' not in rules
        if lane=='orders':
            assert 'Saved inserts dialog close timeout' in prompt and 'retry and reload must both be false' in rules
        submitted.append(prompt)
        log=kwargs['stdout']
        log.write((json.dumps(dict(type='thread.started',thread_id=thread))+'\n').encode())
        log.flush()
        tick(1)
        assert 'submitted_at' not in desktop.read(state/(incident+'.json'))
        log.write(b'{"type":"turn.started"}\n')
        log.flush()
        tick(2)
        receipt=desktop.read(state/(incident+'.json'))
        assert receipt['running_thread']==thread and receipt['submitted_at']==now+2
        assert not links
        desktop.save(folder/'answer.json',dict(outcome='resume',retry=False,reload=False,message='fixture'))
    monkeypatch.setattr(worker.os,'startfile',lambda url:None, raising=False)
    monkeypatch.setattr(subprocess,'run',submit)
    tick(0)
    worker.diagnose(folder,report,'fixture',work,task)
    tick(6)
    tick(8)
    assert links==['codex://threads/'+thread]
    with pytest.raises(FileExistsError):
        worker.diagnose(folder,report,'fixture',work,task)
    assert len(submitted)==1


def test_unknown_send_is_never_replayed(feed,monkeypatch):
    from scripts.studio import recovery_fix as worker
    import subprocess
    folder, state=feed
    calls=[]
    def uncertain(args, **kwargs):
        calls.append(args)
        raise subprocess.TimeoutExpired('fixture',4200)
    monkeypatch.setattr(worker.os,'startfile',lambda url:None, raising=False)
    monkeypatch.setattr(subprocess,'run',uncertain)
    with pytest.raises(subprocess.TimeoutExpired):
        worker.diagnose(folder,dict(lane='editions',incident=folder.name, sent=dict(id="job-12")),'fixture',folder,dict(id='t',owner='o'))
    assert len(calls)==1
