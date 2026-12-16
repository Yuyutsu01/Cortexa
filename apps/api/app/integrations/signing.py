"""Webhook Signatures.

Scheme (both directions)::

    X-Cortexa-Timestamp: <unix seconds>
    X-Cortexa-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>.<raw body>")>

Binding the timestamp into the signed string, and rejecting stale timestamps,
prevents a captured request from being replayed later.
"""

import hashlib
import hmac
import secrets
import time

TIMESTAMP_HEADER = "X-Cortexa-Timestamp"
SIGNATURE_HEADER = "X-Cortexa-Signature"


class SignatureError(Exception):
    """The request signature is missing, malformed, wrong, or expired."""


def generate_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


def sign(secret: str, body: bytes, timestamp: int | None = None) -> dict[str, str]:
    ts = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return {TIMESTAMP_HEADER: str(ts), SIGNATURE_HEADER: f"sha256={digest}"}


def verify(
    secret: str,
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> None:
    """Raise :class:`SignatureError` unless the signature is valid and fresh."""
    if not timestamp or not signature:
        raise SignatureError("Missing signature headers")
    try:
        ts = int(timestamp)
    except ValueError:
        raise SignatureError("Malformed timestamp") from None
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance_seconds:
        raise SignatureError("Signature timestamp outside the allowed window")
    expected = sign(secret, body, ts)[SIGNATURE_HEADER]
    if not hmac.compare_digest(expected, signature.strip()):
        raise SignatureError("Signature mismatch")
