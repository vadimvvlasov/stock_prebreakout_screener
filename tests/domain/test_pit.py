import dataclasses
import itertools
import re
from pathlib import Path

import pytest

import screener.domain
from screener.domain import PitLabel, PitLabelSet

C = PitLabel.PIT_COMPLETE
P = PitLabel.PIT_PARTIAL
S = PitLabel.SURVIVORSHIP_BIASED
D = PitLabel.DATA_COVERAGE_INCOMPLETE
G = PitLabel.GICS_HISTORICAL_UNAVAILABLE

# Hand-written: {C} plus the 11 non-empty subsets of {P,S,D,G} without P and S together.
VALID = [
    {C},
    {P}, {S}, {D}, {G},
    {P, D}, {P, G}, {S, D}, {S, G}, {D, G},
    {P, D, G}, {S, D, G},
]  # fmt: skip


def _all_subsets():
    for size in range(1, 6):
        for combo in itertools.combinations(PitLabel, size):
            yield frozenset(combo)


def test_valid_list_has_twelve_distinct_sets():
    assert len({frozenset(v) for v in VALID}) == 12


@pytest.mark.parametrize(
    "labels", VALID, ids=lambda s: "+".join(sorted(x.name for x in s))
)
def test_label_set_valid_combination_is_accepted(labels):
    assert set(PitLabelSet(labels)) == labels


def test_label_set_all_31_subsets_split_into_12_valid_and_19_invalid():
    valid_keys = {frozenset(v) for v in VALID}
    valid = invalid = 0
    for subset in _all_subsets():
        if subset in valid_keys:
            PitLabelSet(subset)
            valid += 1
        else:
            with pytest.raises(ValueError):
                PitLabelSet(subset)
            invalid += 1
    assert (valid, invalid) == (12, 19)


def test_label_set_duplicates_collapse():
    assert PitLabelSet([P, P]) == PitLabelSet([P])


def test_label_set_input_order_does_not_matter():
    assert PitLabelSet([G, P]) == PitLabelSet([P, G])


def test_label_set_empty_raises_value_error():
    with pytest.raises(ValueError):
        PitLabelSet([])


@pytest.mark.parametrize("other", [P, S, D, G])
def test_label_set_complete_with_other_label_raises_naming_labels(other):
    with pytest.raises(ValueError) as exc:
        PitLabelSet([C, other])
    assert "PIT_COMPLETE" in str(exc.value)
    assert other.name in str(exc.value)


def test_label_set_partial_with_survivorship_raises_naming_labels():
    with pytest.raises(ValueError) as exc:
        PitLabelSet([P, S])
    assert "PIT_PARTIAL" in str(exc.value)
    assert "SURVIVORSHIP_BIASED" in str(exc.value)


def test_label_set_assignment_raises_frozen_instance_error():
    label_set = PitLabelSet([P])
    with pytest.raises(dataclasses.FrozenInstanceError):
        label_set.labels = frozenset([S])


def test_label_set_equal_sets_have_equal_hash_and_one_dict_key():
    a, b = PitLabelSet([P, D]), PitLabelSet([D, P])
    assert hash(a) == hash(b)
    assert {a: 1}[b] == 1


@pytest.mark.parametrize("bad", ["PIT_COMPLETE", None, 1])
def test_label_set_non_label_item_raises_type_error(bad):
    with pytest.raises(TypeError):
        PitLabelSet([bad])


@pytest.mark.parametrize(
    "bad", ["PIT_COMPLETE", "PIT_PARTIAL|GICS_HISTORICAL_UNAVAILABLE"]
)
def test_label_set_bare_string_raises_type_error(bad):
    with pytest.raises(TypeError):
        PitLabelSet(bad)


def test_label_set_iteration_is_canonical_order():
    assert tuple(PitLabelSet([G, D, P])) == (P, D, G)


def test_label_set_len_and_contains():
    label_set = PitLabelSet([G, P])
    assert len(label_set) == 2
    assert P in label_set
    assert S not in label_set


def test_label_set_str_joins_names_in_canonical_order():
    assert str(PitLabelSet([G, D, P])) == (
        "PIT_PARTIAL|DATA_COVERAGE_INCOMPLETE|GICS_HISTORICAL_UNAVAILABLE"
    )


def test_label_set_str_single_label_has_no_separator():
    assert str(PitLabelSet([C])) == "PIT_COMPLETE"


@pytest.mark.parametrize(
    "labels", VALID, ids=lambda s: "+".join(sorted(x.name for x in s))
)
def test_label_set_parse_inverts_str(labels):
    original = PitLabelSet(labels)
    assert PitLabelSet.parse(str(original)) == original


def test_label_set_parse_non_canonical_order_renders_canonical():
    parsed = PitLabelSet.parse("GICS_HISTORICAL_UNAVAILABLE|PIT_PARTIAL")
    assert str(parsed) == "PIT_PARTIAL|GICS_HISTORICAL_UNAVAILABLE"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "BOGUS",
        "pit_partial",
        "PIT_PARTIAL||GICS_HISTORICAL_UNAVAILABLE",
        "|PIT_PARTIAL",
        "PIT_PARTIAL|",
        " PIT_PARTIAL",
        "PIT_PARTIAL ",
        "PIT_PARTIAL | GICS_HISTORICAL_UNAVAILABLE",
        "PIT_COMPLETE|PIT_PARTIAL",
        "PIT_PARTIAL|SURVIVORSHIP_BIASED",
    ],
)
def test_label_set_parse_malformed_or_rule_breaking_raises_value_error(text):
    with pytest.raises(ValueError):
        PitLabelSet.parse(text)


def test_domain_sources_import_only_standard_library():
    forbidden = {"yfinance", "fastapi", "pandas", "numpy", "react", "requests"}
    pattern = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", re.MULTILINE)
    root = Path(screener.domain.__file__).parent
    found = set()
    for source in root.glob("*.py"):
        found |= set(pattern.findall(source.read_text()))
    assert not found & forbidden
    assert found <= {"collections", "dataclasses", "datetime", "enum", "screener"}
