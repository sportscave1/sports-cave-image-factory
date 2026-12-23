"""Show Recovery & Fix dispatches in Codex without starting a second repair.

Read only the local dispatch directory. Never poll the service, acquire its
credentials, submit a prompt, edit a repair task or control a supplier queue.
"""
import json
import os
from pathlib import Path
import time
from uuid import UUID

PROJECT = Path("C:/Dev/AI Agent/Sports Cave OS AI worktree")
REPORTS = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SportsCave/RecoveryFix"
STATE = Path(__file__).resolve().parents[2] / ".local-data/recovery-desktop"
LANES = {"orders", "editions", "design", "ads", "upload", "seo"}


def canonical(value):
    try:
        return isinstance(value, str) and len(value) == 36 and str(UUID(value)) == value
    except ValueError:
        return False


def read(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value), encoding="utf-8")
    temp.replace(path)


def thread_id(path):
    # The CLI can emit warnings before the JSON stream. Ignore commands and outputs.
    with path.open("rb") as log:
        head = log.read(65536)
    thread = None
    for line in head.splitlines():
        if not line.startswith(b"{"):
            continue
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "thread.started" and canonical(event.get("thread_id")):
            thread = event["thread_id"]
        if thread and event.get("type") == "turn.started":
            return thread
    return None


def show(folder, state, launch, now, announce=None):
    receipt = state / (folder.name + ".json")
    seen = read(receipt) if receipt.exists() else {}
    if "thread" in seen or "stopped_before_launch" in seen or (not seen and (folder / "acknowledged.json").exists()):
        return
    report = read(folder / "report.json")
    if (report.get("incident") != folder.name or report.get("lane") not in LANES
            or report.get("held") or report.get("eligible") is False
            or report.get("status") != "Diagnosing"):
        return
    if not (folder / "codex.log").exists() and any(
            (folder / name).is_file() for name in ("result.json", "acknowledged.json")):
        # The eligibility check may retire a superseded claim before process creation.
        save(receipt, dict(seen, stopped_before_launch=now))
        return
    # The controller sends the full prompt once over stdin. Never leave a
    # second prompt in the composer or synthesize a keystroke in another chat.
    if "noticed_at" not in seen:
        if announce and not seen.get("draft_requested"):
            announce(folder, report)
        seen["noticed_at"] = now
        save(receipt, seen)
    if not (folder / "codex.log").exists():
        if now - seen["noticed_at"] >= 900:
            raise TimeoutError("No Codex session started")
        return
    task = read(folder / "task.json")
    if task.get("owner") != "recovery-" + folder.name:
        raise ValueError("Wrong Studio owner")
    thread = thread_id(folder / "codex.log")
    if not thread and now - seen["noticed_at"] >= 180:
        raise TimeoutError("No Codex turn started")
    if not thread:
        return
    # Codex Desktop cannot resume a conversation while exec owns its writer.
    # Only the actual submitted conversation can be opened after the writer exits.
    if "running_thread" not in seen:
        seen.update(running_thread=thread, submitted_at=now)
        save(receipt, seen)
    elif seen["running_thread"] != thread:
        raise ValueError("Thread changed during recovery")
    final = folder / "answer.json"
    ended = (folder / "result.json").exists() or (folder / "acknowledged.json").exists()
    if not ended:
        if not final.is_file() or not final.stat().st_size or now - final.stat().st_mtime < 3:
            return
        if not read(final).get("outcome"):
            raise ValueError("Incomplete worker result")
    launch("codex://threads/" + thread)
    save(receipt, dict(seen, thread=thread, thread_requested=now))


def scan(home, state, launch, now, announce=None):
    errors = {}
    for folder in home.iterdir():
        if len(folder.name) != 36 or not folder.is_dir():
            continue
        try:
            report = folder / "report.json"
            if not report.is_file() or now - report.stat().st_mtime > (5400 if (state / (folder.name + ".json")).exists() else 3600):
                continue
            if canonical(folder.name):
                show(folder, state, launch, now, announce)
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
            errors[folder.name] = type(exc).__name__
    return errors


def monitor(home=REPORTS, state=STATE):
    import msvcrt

    state.mkdir(parents=True, exist_ok=True)
    with (state / "watch.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        heartbeat = 0
        while True:
            now = time.time()
            try:
                errors = scan(home, state, os.startfile, now, notify)
            except OSError as exc:
                errors = {"feed": type(exc).__name__}
            if now >= heartbeat or errors:
                save(state / "health.json", dict(at=now, pid=os.getpid(), errors=errors))
                heartbeat = now + 15
            time.sleep(1)


def notify(folder, report):
    """Show a small nonmodal receipt while the CLI owns the Codex conversation."""
    import subprocess
    import sys
    subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--notice", str(folder)],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def notice(folder):
    import tkinter as tk
    if folder.parent.resolve() != REPORTS.resolve() or not canonical(folder.name):
        return
    report = read(folder / "report.json")
    if report.get("incident") != folder.name or report.get("lane") not in LANES:
        return
    root = tk.Tk()
    root.title("Sports Cave · Recovery & Fix")
    root.configure(bg="#191d1a")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    lane = "Auto Editions" if report["lane"] == "editions" else report["lane"].title()
    tk.Label(root, text=lane + "   /   Codex", bg="#191d1a", fg="#f0cd75",
             font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=18, pady=(12, 2))
    status = tk.StringVar(value="Opening the repair workspace…")
    tk.Label(root, textvariable=status, bg="#191d1a", fg="white", wraplength=344, justify="left",
             font=("Segoe UI", 10)).pack(anchor="w", padx=18, pady=(3, 8))
    busy = "Inspection before dispatch" in (report.get("sent") or {}).get("evidence", [])
    if busy:
        tk.Label(root, text="Photoshop was busy before inspection. Finish any open dialog. The worker will check again.",
                 bg="#191d1a", fg="#d1d6d1", wraplength=340, justify="left",
                 font=("Segoe UI", 10)).pack(anchor="w", padx=18, pady=(0, 8))
    tk.Label(root, text="Incident " + folder.name[:8] + "   ·   Closing this notice leaves recovery running.",
             bg="#191d1a", fg="#b4beb6", wraplength=340, justify="left", font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(2, 14))
    root.geometry("+%d+68" % max(0, root.winfo_screenwidth()-450))
    root.after(12000, lambda: root.attributes("-topmost", False))

    def update():
        try:
            done = folder / "answer.json"
            if done.exists() and done.stat().st_size:
                status.set("Prompt submitted. Diagnosis complete. Opening the Codex conversation.")
                root.after(8000, root.destroy)
                return
            if any((folder / name).exists() for name in ("result.json", "acknowledged.json")):
                status.set("Diagnosis stopped. Check Recovery & Fix before retrying.")
                root.after(15000, root.destroy)
                return
            log = folder / "codex.log"
            if log.is_file() and thread_id(log):
                status.set("Prompt submitted automatically. Codex is diagnosing the failure. The conversation will open when finished.")
            elif log.is_file():
                status.set("Sending the repair prompt to Codex. Waiting for confirmation…")
            elif (folder / "task.json").exists():
                status.set("Checking the failed step before starting Codex…")
        except (OSError, ValueError):
            pass
        root.after(1000, update)
    root.after(0, update)
    root.after(4200000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--notice":
        notice(Path(sys.argv[2]))
    else:
        monitor()
