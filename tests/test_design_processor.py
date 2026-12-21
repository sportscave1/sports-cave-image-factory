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


@pytest.mark.parametrize("failure", ["activation", "method"])
def test_preinvoke_failure_releases_owned_lock_only(tmp_path, failure):
    from scripts.photoshop_dispatch import PhotoshopActivationUnavailable, PhotoshopMethodUnavailable
    error = PhotoshopActivationUnavailable() if failure == "activation" else PhotoshopMethodUnavailable(0x80010001)
    def unavailable():
        raise error
    with pytest.raises(type(error)):
        guarded_dispatch(unavailable, tmp_path)
    assert guarded_dispatch(lambda: "completed", tmp_path) == "completed"

    def changed():
        (tmp_path / "processor.lock").write_text(json.dumps(dict(owner="other")))
        raise error
    with pytest.raises(RuntimeError, match="owner changed"):
        guarded_dispatch(changed, tmp_path)
    assert json.loads((tmp_path / "processor.lock").read_text())["owner"] == "other"


def test_changed_owner_retained(tmp_path):
    lock = tmp_path / "processor.lock"

    def replace_owner():
        lock.write_text(json.dumps(dict(owner="other")))

    with pytest.raises(RuntimeError, match="owner changed"):
        guarded_dispatch(replace_owner, tmp_path)
    assert json.loads(lock.read_text())["owner"] == "other"
