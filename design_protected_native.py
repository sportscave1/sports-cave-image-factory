"""Private Windows Native Messaging host. No remote paths, scripts or credentials."""
import base64
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import time
from tempfile import TemporaryDirectory
from uuid import UUID

from design_protected_contract import VERSION, canonical, fingerprint, signed, source_from
from design_protected_handoff import ApprovedAssets, review_pair

HOME = Path.home() / "AppData/Local/SportsCave/DesignSources"
MASTER_PATH = Path.home() / "Sportscave Dropbox/Sportscave Team Folder/03_ASSETS/designs-canvas.psd"
BLOCK = 4194304
MAX_MESSAGE = 40 * 1024 * 1024


def inspect_native(path):
    from scripts.design_processor import run
    jsx = Path(__file__).parent / "scripts/photoshop/verify_design_original.jsx"
    result = run("var SC_PSD_INSPECT_REQUEST = " + json.dumps({"path": str(path)}) +
                 ";\n" + jsx.read_text(encoding="utf-8"))
    parts = result.split("|")
    if len(parts) != 5 or parts[0] != "verified" or parts[2:] != ["72", "sRGB IEC61966-2.1", "001 / 100"]:
        raise ValueError("Native inspection incomplete")
    return result


class ReviewOpenError(ValueError):
    """Photoshop rejected the private PSD before opening a document."""


def inspect_review(path):
    """Inspect a private copy of an already assembled regular Review PSD."""
    from scripts.design_processor import run
    jsx = Path(__file__).parent / "scripts/photoshop/verify_review_badge.jsx"
    result = run("var SC_PSD_INSPECT_REQUEST = " + json.dumps({"path": str(path)}) +
                 ";\n" + jsx.read_text(encoding="utf-8"), review=True)
    if result == "open failed 8000":
        raise ReviewOpenError("Unverified Review plaque: Photoshop open failed 8000")
    if not result.startswith("verified|"):
        raise ValueError("Unverified Review plaque: " + result[:100])
    return result


def review_download(request, downloads, inspect=inspect_review):
    """Only a new, named, browser-completed PSD in the local Downloads root."""
    import re
    import time
    name, actual = request["name"], request["filename"]
    size, started = request["size"], request["started"]
    if (str(UUID(request["output"])) != request["output"] or
            not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]{1,196}\.psd', name) or
            not re.fullmatch(re.escape(name[:-4]) + r'(?: \([1-9][0-9]*\))?\.psd', actual) or
            type(size) is not int or not 26 <= size <= 512*1024*1024 or
            type(started) is not int or not 0 <= time.time() - started/1000 <= 600):
        raise ValueError("Invalid download receipt")
    path = downloads / actual
    info = path.stat()
    if (path.is_symlink() or not path.is_file() or path.resolve().parent != downloads.resolve()
            or info.st_nlink != 1 or info.st_size != size
            or getattr(info, "st_birthtime", info.st_ctime) < started/1000 - 2):
        raise ValueError("Download identity changed")
    raw = path.read_bytes()
    if len(raw) != size or raw[:6] != b"8BPS\x00\x01":
        raise ValueError("Invalid PSD")
    digest = sha256()
    for pos in range(0, size, BLOCK):
        digest.update(sha256(raw[pos:pos+BLOCK]).digest())
    with TemporaryDirectory(prefix="sc-review-") as directory:
        copy = Path(directory) / (request["output"] + ".psd")
        copy.write_bytes(raw)
        inspection = inspect(copy)
    return raw, dict(descriptor=dict(name=name, size=size, content_hash=digest.hexdigest()),
                     inspection=inspection)


EXPORT_ROOT = Path.home() / "Sportscave Dropbox/Sportscave Team Folder/02_TASKS/03_DESIGNS-LIVE-ONLINE-UPLOADED/99_PSD_NEEDS_REVIEW_DO_NOT_DELETE/Companion Exports"


def review_export(output, root, inspect=inspect_review):
    """Read a single job archive without extracting paths supplied by a ZIP."""
    import re
    import zipfile
    if str(UUID(output)) != output:
        raise ValueError("Invalid output")
    path = root / (output + ".zip")
    if not path.exists():
        return None, {"waiting": True}
    if (path.is_symlink() or path.resolve().parent != root.resolve() or
            not path.is_file() or path.stat().st_size > 513 * 1024 * 1024):
        raise ValueError("Invalid archive")
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) != 2 or any(f.compress_type not in (0, 8) or f.flag_bits & 1 for f in entries):
            raise ValueError("Unexpected ZIP contents")
        psd, side = sorted(entries, key=lambda f: f.filename)
        if (not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]{1,196}\.psd', psd.filename)
                or side.filename != psd.filename[:-4] + ".upload.json"
                or not 26 <= psd.file_size <= 512*1024*1024 or not 1 <= side.file_size <= 30000):
            raise ValueError("Invalid export pair")
        review = json.loads(archive.read(side).decode("utf-8-sig"))
        if (not isinstance(review, dict) or review.get("morning_design_job_id") != output or
                review.get("upload_intent") != "new_product" or review.get("existing_shopify_product_id")
                or any(review.get("dropbox_" + k) for k in ("path", "revision", "file_id"))):
            raise ValueError("Wrong job")
        raw = archive.read(psd)
        if raw[:6] != b"8BPS\x00\x01" or sha256(raw).hexdigest() != review.get("psd_sha256"):
            raise ValueError("PSD does not match manifest")
    with TemporaryDirectory(prefix="sc-export-") as directory:
        copy = Path(directory) / (output + ".psd")
        copy.write_bytes(raw)
        try:
            try:
                inspection = inspect(copy)
            except ReviewOpenError:
                # Only repair a verified ZIP's private copy. Keep its original
                # digest in the archive and bind delivery to the inspected bytes.
                from auto_editions_psd_repair import prune_history
                repaired = copy.with_name("review-repaired.psd")
                if copy.read_bytes() != raw or not prune_history(copy, repaired):
                    raise
                candidate = repaired.read_bytes()
                inspection = inspect(repaired)
                if repaired.read_bytes() != candidate or not inspection.startswith("verified|"):
                    raise ValueError("Unverified repaired Review PSD")
                raw = candidate
                review["psd_sha256"] = sha256(raw).hexdigest()
        except Exception as error:
            # Preserve a bounded local diagnostic without leaking paths to Edge.
            reason = type(error).__name__
            if isinstance(error, ValueError) and str(error).startswith("Unverified Review plaque: "):
                reason = str(error)
            try:
                # A busy retry must not erase the original diagnostic.
                log = HOME / ("review-" + output + ".log")
                entry = dict(failed_at=time.time(), reason=reason)
                if reason == "ProcessorBusy" and log.is_file() and log.stat().st_size <= 2048:
                    try:
                        previous = json.loads(log.read_text(encoding="utf8"))
                        cause = previous.get("previous_failure", previous)
                        if isinstance(cause, dict) and cause.get("reason") in (
                                "PhotoshopActivationUnavailable", "PhotoshopMethodUnavailable",
                                "OSError", "RuntimeError", "TimeoutError"):
                            entry["previous_failure"] = dict(reason=cause["reason"], failed_at=cause.get("failed_at"))
                    except (ValueError, AttributeError):
                        pass
                log.write_text(json.dumps(entry), encoding="utf8")
            except OSError:
                pass
            return None, {"failure": "photoshop"}
    digest = sha256()
    for pos in range(0, len(raw), BLOCK):
        digest.update(sha256(raw[pos:pos+BLOCK]).digest())
    return raw, dict(review=review, inspection=inspection,
                     descriptor=dict(name=psd.filename, size=len(raw), content_hash=digest.hexdigest()))


def png(raw, mode):
    from io import BytesIO
    from PIL import Image
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or raw[24:26] != bytes((8, 2 if mode == "RGB" else 0)):
        raise ValueError("Unexpected PNG channels")
    with Image.open(BytesIO(raw), formats=["PNG"]) as image:
        if (image.size != (2835, 2004) or image.mode != mode or image.n_frames != 1
                or image.info.get("transparency") is not None or image.getexif().get(274, 1) != 1):
            raise ValueError("Use an unrotated opaque master-sized PNG")
        image.load()


def read_approval(home):
    value = json.loads((home / "approved.json").read_text(encoding="utf-8-sig"))
    if set(value) != {"version", "issued", "source", "source_verified", "rights_confirmed"}:
        raise ValueError("Unexpected approval fields")
    source = source_from(value)
    if (str(UUID(source.output)) != source.output or value["version"] != VERSION
            or type(value["issued"]) is not int):
        raise ValueError("Invalid local approval")
    return value, source


class Host:
    def __init__(self, home, template, key, inspect=inspect_native):
        self.home, self.template, self.key, self.inspect = home, template, key, inspect
        self.inputs = {}
        self.psd = None

    def handle(self, request):
        action = request["action"]
        if action == "review_export" and self.psd is None and not self.inputs:
            import zipfile
            try:
                self.psd, result = review_export(request["output"], EXPORT_ROOT)
                if result.get("waiting") and request.get("fallback"):
                    from design_blocked_photo import prepare
                    self.psd, result = prepare(request["output"], request["fallback"],
                                               self.home, self.template, EXPORT_ROOT)
                    if self.psd and (EXPORT_ROOT / (request["output"] + ".zip")).exists():
                        self.psd = None
                        self.psd, result = review_export(request["output"], EXPORT_ROOT)
                return result
            except ValueError:
                return {"failure": "identity"}
            except (OSError, zipfile.BadZipFile):
                # Dropbox can expose a placeholder before its central directory
                # is readable. Keep retrying without weakening identity checks.
                return {"failure": "sync"}
        if action == "review_capabilities":
            return {"review_download": 1}
        if action == "review_download" and self.psd is None and not self.inputs:
            self.psd, result = review_download(request, Path.home() / "Downloads")
            return result
        if action == "read":
            offset = request["offset"]
            if not self.psd or type(offset) is not int or not 0 <= offset < len(self.psd):
                raise ValueError("Invalid offset")
            return dict(offset=offset, data=base64.b64encode(self.psd[offset:offset+524288]).decode())
        approval, src = read_approval(self.home)
        if action == "offer":
            if not self.template.is_file() or self.template.stat().st_size != 239615904:
                raise ValueError("Missing design master")
            original = (self.home / src.output / "original.png").read_bytes()
            png(original, "RGB")
            if sha256(original).hexdigest() != src.original_hash:
                raise ValueError("Approved original changed")
            return signed(self.key, "source-v1", approval)
        if (request["binding"] != fingerprint(approval) or request["output"] != src.output
                or self.psd is not None):
            raise ValueError("Unbound request")
        if action in ("plate", "mask") and action not in self.inputs:
            data = base64.b64decode(request["data"], validate=True)
            png(data, "RGB" if action == "plate" else "L")
            self.inputs[action] = data
            return {"accepted": action}
        if action != "assemble" or set(self.inputs) != {"plate", "mask"}:
            raise ValueError("Incomplete assets")
        metadata = request["metadata"]
        if not isinstance(metadata, dict) or len(canonical(metadata)) > 22000:
            raise ValueError("Invalid metadata")
        if (not all(isinstance(metadata.get(k), str) and metadata[k].strip()
                    for k in ("design_story", "sport"))
                or metadata.get("athletes") != [src.subject]
                or not all(isinstance(metadata.get(k), list) for k in ("teams", "intended_collections"))
                or any(metadata.get(k) for k in ("existing_shopify_product_id", "review_edit_job_id",
                    "design_origin", "dropbox_revision", "dropbox_path", "dropbox_file_id"))):
            raise ValueError("Incomplete or incompatible Review evidence")
        # Never copy arbitrary chat-provided workflow flags into a Review sidecar.
        allowed = {"morning_design_job_id", "upload_intent", "design_story", "sport", "league",
                   "athletes", "teams", "intended_collections", "primary_market", "review_notes",
                   "review_status", "mask_sha256", "plate_sha256", "findings", "rights_notes"}
        if set(metadata) - allowed:
            raise ValueError("Unexpected Review fields")
        original = (self.home / src.output / "original.png").read_bytes()
        png(original, "RGB")
        if src.original_hash == metadata["plate_sha256"]:
            raise ValueError("An original cannot serve as the background")
        job = ApprovedAssets(**asdict(src), mask_hash=metadata["mask_sha256"],
                             plate_hash=metadata["plate_sha256"])
        bundle = dict(self.inputs, original=original, template=self.template.read_bytes())
        names, raw, review = review_pair(job, bundle, metadata, [])
        with TemporaryDirectory(prefix="sc-design-") as temp:
            copy = Path(temp) / (src.output + ".psd")
            copy.write_bytes(raw)
            review["native_inspection"] = self.inspect(copy)
            if sha256(copy.read_bytes()).hexdigest() != review["psd_sha256"]:
                raise ValueError("Inspection changed PSD")
        digest = sha256()
        for start in range(0, len(raw), BLOCK):
            digest.update(sha256(raw[start:start+BLOCK]).digest())
        descriptor = dict(size=len(raw), content_hash=digest.hexdigest())
        proof = dict(descriptor, approval=approval, review_hash=fingerprint(review))
        self.psd = raw
        return dict(descriptor=dict(descriptor, name=names[0],
                    attestation=signed(self.key, "assembly-v1", proof)), review=review)


def main():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if sys.argv[1:] != ["chrome-extension://cakljpcnjfimphkifglkhhilafmkpnmc/"]:
        raise SystemExit(2)
    host = Host(HOME, MASTER_PATH, Ed25519PrivateKey.from_private_bytes((HOME / "signing.key").read_bytes()))
    while header := sys.stdin.buffer.read(4):
        size, = struct.unpack("<I", header)
        if not 0 < size <= MAX_MESSAGE:
            break
        try:
            request = json.loads(sys.stdin.buffer.read(size))
            if request == {"action": "ping"}:
                answer = canonical({"version": VERSION, "protocol": "SC_PROTECTED_V1"})
            else:
                answer = canonical(host.handle(request))
        except Exception:
            answer = canonical({"error": "Protected asset or Photoshop verification failed"})
        sys.stdout.buffer.write(struct.pack("<I", len(answer)) + answer)
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
