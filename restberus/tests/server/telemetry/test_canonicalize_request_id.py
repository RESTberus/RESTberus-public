import pytest

from restberus.server.telemetry.telemetry import canonicalize_request_id

_CANONICAL = "001d73cc-fb17-4d07-a391-a7b5a9e1d5d7"


@pytest.mark.parametrize(
    "mutated,actual",
    [
        ("001d73cc-fb17-9d07-a391-a7b5a9e1d5d7", _CANONICAL),
        ("001d73cc-fb17-ad07-a391-a7b5a9e1d5d7", _CANONICAL),
        ("001d73cc-fb17-bd07-a391-a7b5a9e1d5d7", _CANONICAL),
        (_CANONICAL, _CANONICAL),
    ],
)
def test_mutated_nibble_normalized_to_4(mutated: str, actual: str) -> None:
    assert canonicalize_request_id(mutated) == actual
