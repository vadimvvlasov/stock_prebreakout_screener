import json

import pytest

from screener.execution.search_space import parse_search_space


def space(*params):
    return json.dumps({"parameters": list(params)})


INT = {"name": "n", "type": "int", "low": 1, "high": 5}
FLT = {"name": "x", "type": "float", "low": 0.5, "high": 2.0, "log": True}
CAT = {"name": "c", "type": "categorical", "choices": ["a", "b"]}


def test_parse_valid_space_keeps_order_and_fields():
    parsed = parse_search_space(space(INT, FLT, CAT))
    assert [p.name for p in parsed.params] == ["n", "x", "c"]
    assert parsed.params[1].log is True and parsed.params[1].high == 2.0
    assert parsed.params[2].choices == ("a", "b")


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        (json.dumps({"parameters": []}), "at least one"),
        (json.dumps({}), "at least one"),
        (space(INT, dict(INT)), "'n': duplicate name"),
        (space({"name": "q", "type": "str"}), "'q': unknown type"),
        (space({**INT, "low": 6}), "'n': low 6 > high 5"),
        (space({**FLT, "low": 0}), "'x': log needs low > 0"),
        (space({**INT, "log": True, "low": -1}), "'n': log needs low > 0"),
        (space({**INT, "low": 1.5}), "'n': low must be an integer"),
        (space({**INT, "high": None}), "'n': high must be a finite number"),
        (space({**FLT, "high": float("nan")}), "'x': high must be a finite"),
        (space({**CAT, "choices": []}), "'c': choices must be a non-empty"),
        (space({**CAT, "choices": ["a", "a"]}), "'c': duplicate choices"),
        (space({**CAT, "choices": [1, True]}), "'c': duplicate choices"),
        (space({**CAT, "choices": [[1]]}), "'c': choices must be scalar"),
        (space({**CAT, "low": 1}), "'c': low/high/log not for categorical"),
        (space({**INT, "choices": [1]}), "'n': choices only for categorical"),
        (space({**INT, "extra": 1}), "'n': unknown keys"),
        (space({**INT, "name": "value"}), "'value': reserved name"),
        (space({**INT, "name": ""}), "non-empty string"),
    ],
)
def test_parse_invalid_space_raises_value_error_naming_parameter(text, fragment):
    with pytest.raises(ValueError, match=fragment):
        parse_search_space(text)


def test_parse_low_equals_high_is_allowed():
    parsed = parse_search_space(space({**INT, "low": 3, "high": 3}))
    assert parsed.params[0].low == parsed.params[0].high == 3
