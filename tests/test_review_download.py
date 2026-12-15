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
