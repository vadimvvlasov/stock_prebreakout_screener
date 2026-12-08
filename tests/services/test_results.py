from dataclasses import replace

import pytest

from screener.services.errors import InvalidResultError
from screener.services.results import (
    CheckStatus,
    EntryStatus,
    MandatoryCheckId,
    ResultState,
    TradeEntryStatus,
)
from tests.support.runs import candidate


def test_valid_detail_is_accepted():
    assert candidate("AAA").item.mandatory_passed is True


def test_checks_must_be_nine_in_order():
    detail = candidate("AAA")
    with pytest.raises(InvalidResultError):
        replace(detail, checks=detail.checks[::-1])
    with pytest.raises(InvalidResultError):
        replace(detail, checks=detail.checks[:8])


def test_score_groups_must_be_six_in_order():
    detail = candidate("AAA")
    with pytest.raises(InvalidResultError):
        replace(detail.score, groups=detail.score.groups[1:])


def test_relative_strength_must_have_three_roles_in_order():
    detail = candidate("AAA")
    with pytest.raises(InvalidResultError):
        replace(detail, relative_strength=detail.relative_strength[:2])


def test_unknown_check_counts_as_failed():
    detail = candidate("AAA")
    checks = tuple(
        replace(c, status=CheckStatus.UNKNOWN) if c.id is MandatoryCheckId.RS_LINE else c
        for c in detail.checks
    )
    with pytest.raises(InvalidResultError):  # still claims mandatory_passed
        replace(detail, checks=checks)
    item = replace(detail.item, state=ResultState.NOT_CANDIDATE, mandatory_passed=False,
                   failed_check_ids=(MandatoryCheckId.RS_LINE,))
    assert replace(detail, item=item, checks=checks).item.failed_check_ids == (
        MandatoryCheckId.RS_LINE,
    )


def test_not_applicable_check_passes():
    detail = candidate("AAA")
    checks = tuple(
        replace(c, status=CheckStatus.NOT_APPLICABLE)
        if c.id is MandatoryCheckId.CORRECTION_RESILIENCE else c
        for c in detail.checks
    )
    assert replace(detail, checks=checks).item.mandatory_passed is True


def test_failed_checks_force_not_candidate_state():
    detail = candidate("EEE", failed=[MandatoryCheckId.BASE_WINDOW])
    with pytest.raises(InvalidResultError):
        replace(detail, item=replace(detail.item, state=ResultState.PRE_BREAKOUT))


def test_score_total_must_match_score_block():
    detail = candidate("AAA", score=50.0)
    with pytest.raises(InvalidResultError):
        replace(detail, item=replace(detail.item, score_total=51.0))


def test_trade_entry_status_is_domain_entry_status_plus_pending():
    assert {s.value for s in TradeEntryStatus} == {s.value for s in EntryStatus} | {"pending"}
