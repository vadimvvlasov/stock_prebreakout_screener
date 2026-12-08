"""Opaque keyset cursors bound to their query context (ADR-035).

Token: ``base64url(payload) "." checksum``. The payload is canonical JSON
``{"v": 1, "c": <context fingerprint>, "k": <keyset position>}``; the checksum
is the first 16 hex chars of its SHA-256. The fingerprint is the SHA-256 of the
canonical JSON of the query context (resource, run id, filters, sort), so the
cursor holds no SQL, no column name and no filter values. A cursor used with
another context, or one that was cut or edited, raises ``InvalidCursorError``.
The checksum detects damage, it is not a signature: a forged cursor can only
point at another position in a query the caller may run anyway.
"""

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from typing import Any

from screener.services.errors import InvalidCursorError
from screener.services.normalize import canonical_json

VERSION = 1
MAX_TOKEN_LENGTH = 2048
_CHECKSUM_LENGTH = 16


def fingerprint(context: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(context).encode("utf-8")).hexdigest()


def _checksum(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:_CHECKSUM_LENGTH]


def encode_cursor(context: Mapping[str, Any], position: list[Any]) -> str:
    payload = canonical_json({"v": VERSION, "c": fingerprint(context), "k": position})
    raw = payload.encode("utf-8")
    body = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{body}.{_checksum(raw)}"


def decode_cursor(token: str, context: Mapping[str, Any]) -> list[Any]:
    """The keyset position stored in ``token``; the caller checks its types."""
    if not isinstance(token, str) or not 0 < len(token) <= MAX_TOKEN_LENGTH:
        raise InvalidCursorError
    body, dot, checksum = token.partition(".")
    if not dot:
        raise InvalidCursorError
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        if _checksum(raw) != checksum:
            raise InvalidCursorError
        data = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise InvalidCursorError from None
    valid = (
        isinstance(data, dict)
        and set(data) == {"v", "c", "k"}
        and data["v"] == VERSION
        and data["c"] == fingerprint(context)
        and isinstance(data["k"], list)
    )
    if not valid:
        raise InvalidCursorError
    return data["k"]
