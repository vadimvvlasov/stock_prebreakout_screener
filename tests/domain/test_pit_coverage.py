import dataclasses

import pytest

from screener.domain import (
    ClassificationSource,
    PitCoverageInputs,
    PitLabel,
    PitLabelSet,
    UniverseSource,
    compute_pit_labels,
)
from tests.domain.test_pit import VALID

C = PitLabel.PIT_COMPLETE
P = PitLabel.PIT_PARTIAL
S = PitLabel.SURVIVORSHIP_BIASED
D = PitLabel.DATA_COVERAGE_INCOMPLETE
G = PitLabel.GICS_HISTORICAL_UNAVAILABLE

CUR = UniverseSource.CURRENT_LIST
PAR = UniverseSource.RECONSTRUCTED_PARTIAL
COM = UniverseSource.RECONSTRUCTED_COMPLETE
UUN = UniverseSource.UNKNOWN
HIS = ClassificationSource.HISTORICAL
CCUR = ClassificationSource.CURRENT
CUN = ClassificationSource.UNKNOWN

# Hand-written: universe adds S (current/unknown) or P (partial); prices False/None add D;
# classification current/unknown adds G; nothing added means {C}.
TABLE = [
    (CUR, True, HIS, {S}), (CUR, True, CCUR, {S, G}), (CUR, True, CUN, {S, G}),
    (CUR, False, HIS, {S, D}), (CUR, False, CCUR, {S, D, G}), (CUR, False, CUN, {S, D, G}),
    (CUR, None, HIS, {S, D}), (CUR, None, CCUR, {S, D, G}), (CUR, None, CUN, {S, D, G}),
    (PAR, True, HIS, {P}), (PAR, True, CCUR, {P, G}), (PAR, True, CUN, {P, G}),
    (PAR, False, HIS, {P, D}), (PAR, False, CCUR, {P, D, G}), (PAR, False, CUN, {P, D, G}),
    (PAR, None, HIS, {P, D}), (PAR, None, CCUR, {P, D, G}), (PAR, None, CUN, {P, D, G}),
    (COM, True, HIS, {C}), (COM, True, CCUR, {G}), (COM, True, CUN, {G}),
    (COM, False, HIS, {D}), (COM, False, CCUR, {D, G}), (COM, False, CUN, {D, G}),
    (COM, None, HIS, {D}), (COM, None, CCUR, {D, G}), (COM, None, CUN, {D, G}),
    (UUN, True, HIS, {S}), (UUN, True, CCUR, {S, G}), (UUN, True, CUN, {S, G}),
    (UUN, False, HIS, {S, D}), (UUN, False, CCUR, {S, D, G}), (UUN, False, CUN, {S, D, G}),
    (UUN, None, HIS, {S, D}), (UUN, None, CCUR, {S, D, G}), (UUN, None, CUN, {S, D, G}),
]  # fmt: skip

BEST = (COM, True, HIS)


def _run(universe, prices, classification):
    return compute_pit_labels(PitCoverageInputs(universe, prices, classification))


def test_table_covers_all_36_distinct_input_combinations():
    assert len(TABLE) == 36
    assert len({(u, p, c) for u, p, c, _ in TABLE}) == 36


@pytest.mark.parametrize("universe,prices,classification,expected", TABLE)
def test_compute_pit_labels_combination_gives_expected_set(
    universe, prices, classification, expected
):
    assert set(_run(universe, prices, classification)) == expected


def test_compute_pit_labels_only_best_combination_gives_pit_complete():
    complete = [(u, p, c) for u, p, c, _ in TABLE if _run(u, p, c) == PitLabelSet([C])]
    assert complete == [BEST]


@pytest.mark.parametrize(
    "flipped",
    [(CUR, True, HIS), (PAR, True, HIS), (UUN, True, HIS)]
    + [(COM, False, HIS), (COM, None, HIS)]
    + [(COM, True, CCUR), (COM, True, CUN)],
)
def test_compute_pit_labels_flipping_one_fact_removes_pit_complete(flipped):
    assert C not in _run(*flipped)


def test_compute_pit_labels_every_result_is_accepted_by_label_set():
    for u, p, c, _ in TABLE:
        assert isinstance(_run(u, p, c), PitLabelSet)


def test_compute_pit_labels_produces_each_of_the_12_valid_sets():
    produced = {frozenset(_run(u, p, c)) for u, p, c, _ in TABLE}
    assert produced == {frozenset(v) for v in VALID}


@pytest.mark.parametrize(
    "unknown,known",
    [
        ((UUN, True, HIS), (CUR, True, HIS)),
        ((COM, None, HIS), (COM, False, HIS)),
        ((COM, True, CUN), (COM, True, CCUR)),
    ],
)
def test_compute_pit_labels_unknown_fact_gives_same_labels_as_known_bad_fact(
    unknown, known
):
    assert PitCoverageInputs(*unknown) != PitCoverageInputs(*known)
    assert _run(*unknown) == _run(*known)


@pytest.mark.parametrize(
    "args",
    [
        ("current_list", True, HIS),
        (COM, True, "historical"),
        (COM, 1, HIS),
        (COM, 0, HIS),
        (COM, "yes", HIS),
        (None, True, HIS),
        (COM, True, None),
    ],
)
def test_inputs_bad_type_raises_type_error(args):
    with pytest.raises(TypeError):
        PitCoverageInputs(*args)


def test_inputs_assignment_raises_frozen_instance_error():
    inputs = PitCoverageInputs(*BEST)
    with pytest.raises(dataclasses.FrozenInstanceError):
        inputs.prices_complete = False


def test_compute_pit_labels_repeated_calls_give_equal_result_and_keep_input():
    inputs = PitCoverageInputs(CUR, None, CUN)
    before = dataclasses.replace(inputs)
    assert compute_pit_labels(inputs) == compute_pit_labels(inputs)
    assert inputs == before


def test_inputs_equal_values_have_equal_hash_and_one_dict_key():
    a, b = PitCoverageInputs(*BEST), PitCoverageInputs(*BEST)
    assert hash(a) == hash(b)
    assert {a: 1}[b] == 1


def test_compute_pit_labels_result_renders_in_canonical_order():
    assert str(_run(CUR, None, CUN)) == (
        "SURVIVORSHIP_BIASED|DATA_COVERAGE_INCOMPLETE|GICS_HISTORICAL_UNAVAILABLE"
    )
