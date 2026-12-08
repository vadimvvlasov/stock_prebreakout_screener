import base64

import pytest

from screener.services.cursors import MAX_TOKEN_LENGTH, decode_cursor, encode_cursor
from screener.services.errors import InvalidCursorError

CONTEXT = {"r": "candidates", "run": "r1", "sort": "score", "order": "desc"}


@pytest.mark.parametrize("position", [[80.5, "AAA"], [None, "BBB"], ["2025-03-03", "t1"]])
def test_round_trip_returns_the_position(position):
    assert decode_cursor(encode_cursor(CONTEXT, position), CONTEXT) == position


def test_cursor_is_url_safe_and_opaque():
    token = encode_cursor(CONTEXT, [1.0, "AAA"])
    assert set(token) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")
    raw = base64.urlsafe_b64decode(token.partition(".")[0] + "==").decode()
    assert "score" not in raw and "candidates" not in raw


@pytest.mark.parametrize("change", [{"run": "r2"}, {"sort": "ticker"}, {"order": "asc"}, {"q": "a"}])
def test_other_context_is_rejected(change):
    token = encode_cursor(CONTEXT, [1.0, "AAA"])
    with pytest.raises(InvalidCursorError):
        decode_cursor(token, CONTEXT | change)


def test_context_key_order_does_not_matter():
    token = encode_cursor(CONTEXT, [1.0, "AAA"])
    assert decode_cursor(token, dict(reversed(list(CONTEXT.items())))) == [1.0, "AAA"]


@pytest.mark.parametrize(
    "mangle",
    [
        lambda t: t[:-1],
        lambda t: t[: len(t) // 2],
        lambda t: t.replace(".", ""),
        lambda t: "x" + t,
        lambda t: "",
        lambda t: "%%%.abc",
        lambda t: "a" * (MAX_TOKEN_LENGTH + 1),
    ],
)
def test_damaged_cursor_is_rejected(mangle):
    with pytest.raises(InvalidCursorError):
        decode_cursor(mangle(encode_cursor(CONTEXT, [1.0, "AAA"])), CONTEXT)
