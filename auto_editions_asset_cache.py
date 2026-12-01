"""Bounded disposable cache of checksum-verified prepared PNG bytes.

Dropbox remains authoritative storage. Authorization and source revision checks
remain in the caller; this cache never contains credentials or PSDs.
"""
from collections import OrderedDict
from pathlib import Path
import tempfile
import threading
import hashlib

class AssetCache:
    def __init__(self, max_bytes=512 * 1024 * 1024):
        self.max_bytes = max_bytes
        self.entries = OrderedDict()
        self.lock = threading.Lock()
        self.directory = None
        self.pins = {}

    @staticmethod
    def _verified_copy(source, destination, digest):
        checksum=hashlib.sha256()
        with Path(source).open('rb') as incoming, Path(destination).open('wb') as outgoing:
            for block in iter(lambda:incoming.read(1024*1024),b''):
                checksum.update(block);outgoing.write(block)
        return checksum.hexdigest()==digest

    def copy(self, digest, destination):
        with self.lock:
            path = self.entries.get(digest)
            if path is None:
                return False
            self.pins[digest]=self.pins.get(digest,0)+1
            self.entries.move_to_end(digest)
        valid=False
        try:
            valid=self._verified_copy(path,destination,digest)
            return valid
        except FileNotFoundError:
            return False
        finally:
            with self.lock:
                self.pins[digest]-=1
                if not valid and self.entries.get(digest)==path:self.entries.pop(digest,None)
                if not valid and not self.pins[digest]:path.unlink(missing_ok=True)
                if not self.pins[digest]:self.pins.pop(digest,None)
            if not valid:Path(destination).unlink(missing_ok=True)

    def remember(self, digest, source):
        source = Path(source)
        size = source.stat().st_size
        if size > self.max_bytes:
            return
        with self.lock:
            if self.directory is None:
                self.directory = tempfile.TemporaryDirectory(prefix='sc-prepared-cache-')
            if digest in self.entries:
                self.entries.move_to_end(digest)
                return
            directory=self.directory.name
        handle=tempfile.NamedTemporaryFile(prefix='incoming-',dir=directory,delete=False);staging=Path(handle.name);handle.close()
        try:
            if not self._verified_copy(source,staging,digest):return
            size=staging.stat().st_size
            if size>self.max_bytes:return
            with self.lock:
                if digest in self.entries:return
                total=sum(p.stat().st_size for p in self.entries.values() if p.is_file())
                for key,path in list(self.entries.items()):
                    if total+size<=self.max_bytes:break
                    if self.pins.get(key):continue
                    try:
                        old_size=path.stat().st_size if path.is_file() else 0;path.unlink(missing_ok=True)
                    except OSError:continue
                    self.entries.pop(key);total-=old_size
                if total+size>self.max_bytes:return
                target=Path(directory)/digest
                try:staging.replace(target)
                except PermissionError:return  # An older reader still owns this disposable cache path.
                self.entries[digest]=target
        finally:
            staging.unlink(missing_ok=True)


prepared_assets = AssetCache()

# Disposable validated bytes only; Dropbox remains the durable archive. Every
# download still checks its current account, allocation and archived revision.
output_assets = AssetCache(max_bytes=256 * 1024 * 1024)
