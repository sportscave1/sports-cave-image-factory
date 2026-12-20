import pytest

from recovery_edge_probe import complete


@pytest.mark.parametrize(
    "received, expected, verified, result",
    [
        pytest.param(3, 3, False, False, id="unverified"),
        pytest.param(3, 3, None, False, id="missing-receipt"),
        pytest.param(2, 3, True, False, id="partial"),
        pytest.param(4, 3, True, False, id="excess"),
        pytest.param(0, 0, True, False, id="zero"),
        pytest.param(-1, -1, True, False, id="negative"),
        pytest.param(3, 3, True, True, id="success"),
    ],
)
def test_complete(received, expected, verified, result):
    assert complete(received, expected, verified) is result
