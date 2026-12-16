"""Webhook signature scheme."""

import pytest

from app.integrations.signing import (
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    SignatureError,
    sign,
    verify,
)

SECRET = "whsec_test"
BODY = b'{"email":"a@b.co","body":"hi"}'


def test_valid_signature_verifies() -> None:
    headers = sign(SECRET, BODY, timestamp=1_000_000)
    verify(SECRET, BODY, headers[TIMESTAMP_HEADER], headers[SIGNATURE_HEADER], now=1_000_010)


@pytest.mark.parametrize(
    ("secret", "body", "now", "reason"),
    [
        ("wrong", BODY, 1_000_010, "mismatch"),
        (SECRET, BODY + b" ", 1_000_010, "mismatch"),
        (SECRET, BODY, 1_000_000 + 3600, "window"),
    ],
)
def test_tampered_or_replayed_requests_fail(
    secret: str, body: bytes, now: int, reason: str
) -> None:
    headers = sign(SECRET, BODY, timestamp=1_000_000)
    with pytest.raises(SignatureError, match=reason):
        verify(secret, body, headers[TIMESTAMP_HEADER], headers[SIGNATURE_HEADER], now=now)


def test_missing_headers_fail() -> None:
    with pytest.raises(SignatureError):
        verify(SECRET, BODY, None, None)
