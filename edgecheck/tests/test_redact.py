from collections.abc import Iterator

import pytest

from edgecheck.redact import clear_secrets, redact, register_secret


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    clear_secrets()
    yield
    clear_secrets()


def test_redacts_registered_secret() -> None:
    register_secret("cf-test-token-XXXX")
    assert redact("Bearer cf-test-token-XXXX failed") == "Bearer *** failed"


def test_short_secrets_ignored() -> None:
    register_secret("abc")
    assert redact("abc abc") == "abc abc"


def test_longest_first() -> None:
    register_secret("secret")
    register_secret("secret-extended")
    assert redact("x secret-extended y") == "x *** y"


def test_no_secrets_passthrough() -> None:
    assert redact("nothing here") == "nothing here"
