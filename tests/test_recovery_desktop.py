import json
import os
import time
from urllib.parse import urlsplit, parse_qs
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


def test_prefill_then_follow_matching_turn_once(feed):
    folder, state = feed
    links = []
    now = time.time()
    def tick(delta):
        assert desktop.scan(folder.parent, state, links.append, now+delta) == {}
    tick(0)
    tick(1)
    query = parse_qs(urlsplit(links[0]).query)
    assert query["path"] == [str(desktop.PROJECT)]
    prompt, = query["prompt"]
    assert "ICC" in prompt and "private" not in prompt and folder.name in prompt
    assert "reporting defect" in prompt
    thread = str(uuid4())
    log = folder / "codex.log"
    log.write_text("Warning\n" + json.dumps(dict(type="thread.started", thread_id=thread)) + "\n")
    tick(6)
    assert len(links) == 1
    with log.open("a") as stream:
        stream.write('{"type":"turn.started"}\n')
    tick(7)
    tick(8)
    assert len(links) == 1
    assert desktop.read(state / (folder.name + ".json"))["running_thread"] == thread
    final = folder / "answer.json"
    final.touch()
    tick(9)
    assert len(links) == 1
    desktop.save(final, {"outcome": "patch"})
    os.utime(final, (now+9, now+9))
    tick(10)
    assert len(links) == 1
    tick(13)
    tick(14)
    assert links[1:] == ["codex://threads/" + thread]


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
    assert desktop.scan(folder.parent, state, refused, now) == {folder.name: "OSError"}
    links = []
    assert not desktop.scan(folder.parent, state, links.append, now+1)
    assert len(links) == 1
    assert desktop.scan(folder.parent, state, links.append, now+200) == {folder.name: "TimeoutError"}
    assert len(links) == 1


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
