"""Serialize the design host with Print, Editions and Mockups on this PC."""
import json
import os
from pathlib import Path
import secrets
import time

from scripts.photoshop_dispatch import PhotoshopActivationUnavailable, PhotoshopMethodUnavailable


class ProcessorBusy(TimeoutError):
    pass


def guarded_dispatch(call, folder, wait=0):
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / "processor.lock"
    owner = secrets.token_hex(16)
    deadline = time.monotonic() + wait
    while True:
        try:
            handle = lock.open("x", encoding="utf8")
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ProcessorBusy("Photoshop processor occupied or awaiting inspection")
            time.sleep(0.25)
    with handle:
        json.dump(dict(owner=owner, pid=os.getpid(), created_at=time.time()), handle)
        handle.flush()
        os.fsync(handle.fileno())
    def release_owned():
        if json.loads(lock.read_text(encoding="utf8")).get("owner") != owner:
            raise RuntimeError("Photoshop processor owner changed")
        lock.unlink()

    # Only these typed failures prove Invoke never ran. Lost responses,
    # exceptions during JSX execution and uncertain cleanup retain the lock.
    try:
        result = call()
    except (PhotoshopActivationUnavailable, PhotoshopMethodUnavailable):
        release_owned()
        raise
    release_owned()
    return result


def run(script, *, review=False):
    from scripts import photoshop_dispatch
    return guarded_dispatch(lambda: photoshop_dispatch.run(script),
        Path.home() / "Documents/SportsCavePrintJobs", wait=0 if review else 90)
