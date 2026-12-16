import time
from uuid import uuid4

import pytest

from design_protected_native import review_download


def test_review_download_requires_new_exact_psd_and_inspects_private_copy(tmp_path):
    raw = b"8BPS\x00\x01" + bytes(30)
    source = tmp_path / "Review(1) (2).psd"
    source.write_bytes(raw)
    req = dict(output=str(uuid4()), name="Review(1).psd", filename=source.name,
               started=int(time.time()*1000), size=len(raw))

    def inspect(path):
        assert path != source and path.read_bytes() == raw
        path.write_bytes(b"changed")
        return "verified|28|001 / 100"

    original, result = review_download(req, tmp_path, inspect)
    assert original == source.read_bytes() == raw
    assert result["descriptor"]["name"] == req["name"]
    for change in (dict(started=req["started"]-601000), dict(name="../Review(1).psd"),
                   dict(filename="different.psd"), dict(size=26), dict(output="wrong")):
        with pytest.raises(ValueError):
            review_download(req | change, tmp_path, inspect)
    source.write_bytes(bytes(len(raw)))
    with pytest.raises(ValueError):
        review_download(req, tmp_path, inspect)


def test_incomplete_sync_retries_without_releasing_bytes(tmp_path, monkeypatch):
    import design_protected_native as native
    monkeypatch.setattr(native, "EXPORT_ROOT", tmp_path)
    job = str(uuid4())
    host = native.Host(tmp_path, None, None)
    (tmp_path / (job + ".zip")).write_bytes(b"PK")
    assert host.handle(dict(action="review_export", output=job)) == {"failure": "sync"}
    assert host.psd is None
    assert host.handle(dict(action="review_export", output="../file")) == {"failure": "identity"}


@pytest.mark.parametrize("case", ["open", "badge", "busy", "second_failure", "changed", "no_history"])
def test_export_rechecks_only_open_failures_and_binds_repaired_bytes(tmp_path, monkeypatch, case):
    import hashlib
    import json
    import zipfile
    import design_protected_native as native
    from test_auto_editions_psd_repair import fixture

    monkeypatch.setattr(native, "HOME", tmp_path)
    job = str(uuid4())
    source = tmp_path / "Original.psd"
    used, unused, layers, composite, _ = fixture(source, orphan=case != "no_history")
    original = source.read_bytes()
    manifest = dict(morning_design_job_id=job, upload_intent="new_product",
                    psd_sha256=hashlib.sha256(original).hexdigest())
    archive = tmp_path / (job + ".zip")
    with zipfile.ZipFile(archive, "w") as z:
        z.write(source, source.name)
        z.writestr("Original.upload.json", json.dumps(manifest))
    before = archive.read_bytes()
    calls = []

    def inspect(path):
        calls.append(path.read_bytes())
        if case == "busy":
            raise TimeoutError()
        if case == "badge" or len(calls) > 1 and case == "second_failure":
            raise ValueError("Unverified Review plaque: hidden badge")
        if len(calls) == 1:
            raise native.ReviewOpenError()
        if case == "changed":
            path.write_bytes(b"changed")
        return "verified|28|001 / 100"

    raw, result = native.review_export(job, tmp_path, inspect)
    assert archive.read_bytes() == before and calls[0] == original
    assert len(calls) == (1 if case in ("badge", "busy", "no_history") else 2)
    if case != "open":
        assert raw is None and result == {"failure": "photoshop"}
        return
    assert raw == calls[1] and layers in raw and raw.endswith(composite)
    assert used.encode() in raw and unused.encode() not in raw
    assert result["review"] == dict(manifest, psd_sha256=hashlib.sha256(raw).hexdigest())
    assert result["descriptor"]["size"] == len(raw)
    assert result["descriptor"]["content_hash"] == hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest()
