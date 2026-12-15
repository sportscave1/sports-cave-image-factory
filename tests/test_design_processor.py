import json
import pytest
from scripts.design_processor import guarded_dispatch, ProcessorBusy


def test_invalid_artwork_releases_for_next_design(tmp_path):
    assert guarded_dispatch(lambda: "missing badge", tmp_path) == "missing badge"
    assert guarded_dispatch(lambda: "verified", tmp_path) == "verified"


def test_uncertain_processing_blocks_reentry(tmp_path):
    with pytest.raises(ZeroDivisionError):
        guarded_dispatch(lambda: 1 / 0, tmp_path)
    lock = tmp_path / "processor.lock"
    receipt = lock.read_bytes()
    with pytest.raises(ProcessorBusy):
        guarded_dispatch(lambda: pytest.fail("overlap"), tmp_path)
    assert lock.read_bytes() == receipt


def test_changed_owner_retained(tmp_path):
    lock = tmp_path / "processor.lock"

    def replace_owner():
        lock.write_text(json.dumps(dict(owner="other")))

    with pytest.raises(RuntimeError, match="owner changed"):
        guarded_dispatch(replace_owner, tmp_path)
    assert json.loads(lock.read_text())["owner"] == "other"
