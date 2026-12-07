"""Bounded local verification; SQL ownership survives process loss.

This accelerates the existing durable queue, never replaces it. Fresh immutable
assets remain private until verification finishes; crash recovery uses cloud.
"""
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading

SLOT=threading.BoundedSemaphore(1)
LOG=logging.getLogger(__name__)


def schedule(service,assets,job,manifest,root):
    if not SLOT.acquire(blocking=False):return False
    folder=None
    try:
        folder=tempfile.TemporaryDirectory(prefix='sc-technical-import-')
        for asset in [manifest['master'],*manifest['patches'].values()]:
            name=asset['name']
            if Path(name).name!=name:raise ValueError('Unsafe verification asset name.')
            source=Path(root)/name;target=Path(folder.name)/name
            if source.is_symlink() or not source.is_file():raise ValueError('Missing local verification asset.')
            try:os.link(source,target)
            except OSError:shutil.copyfile(source,target)
        def run():
            try:
                service.run_one(assets,pid=job['product_gid'],local_root=folder.name,job=job)
            except Exception:
                LOG.exception('technical_import_recovery_pending preparation=%s',job['preparation_hash'])
                try:service.fail(job,'Local verification interrupted; retained cloud assets will be verified.',True)
                except Exception:LOG.warning('technical_import_lease_recovery_pending')
            finally:
                try:folder.cleanup()
                finally:SLOT.release()
        threading.Thread(target=run,name='edition-import-verification',daemon=True).start()
        return True
    except Exception:
        try:
            if folder is not None:folder.cleanup()
        finally:SLOT.release()
        raise
