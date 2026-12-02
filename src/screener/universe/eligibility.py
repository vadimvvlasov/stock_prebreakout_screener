"""Universe eligibility policy: which listed instruments are common stocks.

The policy is an ordered tuple of ``Rule`` objects (data). The first rule that
matches a listing decides; a listing matched by no rule is ``review``, never
``include``. A new category is a new ``Rule`` in the tuple, the engine does not
change. See ``docs/decisions/ADR-002-universe-eligibility.md``.

Pure module: no I/O, no pandas.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from screener.universe.nasdaq_trader import Listing


class EligibilityDecision(StrEnum):
    INCLUDE = "include"
    EXCLUDE = "exclude"
    REVIEW = "review"


@dataclass(frozen=True)
class EligibilityResult:
    symbol: str
    decision: EligibilityDecision
    reason: str


Matcher = Callable[[Listing, str], bool]


@dataclass(frozen=True)
class Rule:
    """``matches`` gets the listing and its normalised name (lower case,
    single spaces)."""

    name: str
    decision: EligibilityDecision
    reason: str
    matches: Matcher


def flag_rule(
    name: str, attribute: str, decision: EligibilityDecision, reason: str
) -> Rule:
    return Rule(
        name, decision, reason, lambda listing, _: bool(getattr(listing, attribute))
    )


def name_rule(
    name: str, pattern: str, decision: EligibilityDecision, reason: str
) -> Rule:
    compiled = re.compile(pattern)
    return Rule(
        name, decision, reason, lambda _, text: compiled.search(text) is not None
    )


_X = EligibilityDecision.EXCLUDE
_I = EligibilityDecision.INCLUDE
_R = EligibilityDecision.REVIEW

DEFAULT_RULES: tuple[Rule, ...] = (
    flag_rule("test_issue", "test_issue", _X, "test issue flag is set"),
    flag_rule("etf", "etf", _X, "ETF flag is set"),
    name_rule("warrant", r"\bwarrants?\b", _X, "warrant (name pattern)"),
    name_rule("right", r"\brights\b|\bright$", _X, "right (name pattern)"),
    name_rule("unit", r"\bunits?\b", _X, "unit (name pattern)"),
    name_rule(
        "preferred", r"\bpreferred\b|\bpfd\b", _X, "preferred share (name pattern)"
    ),
    name_rule(
        "debt",
        r"\bnotes?\b|\bbonds?\b|\bdebentures?\b",
        _X,
        "note, bond or debenture (name pattern)",
    ),
    name_rule(
        "partnership_interest",
        r"\blimited partner(?:ship)? interests?\b|\btrust units?\b",
        _X,
        "limited-partnership or trust interest (name pattern)",
    ),
    name_rule(
        "spac",
        r"\bacquisition\s+(?:corp(?:oration)?|co(?:mpany)?|holdings)\b|\bblank check\b",
        _X,
        "SPAC (name heuristic)",
    ),
    name_rule(
        "adr",
        r"\bamerican depositary\b|\bads\b|\badrs?\b",
        _X,
        "ADR/ADS: depositary receipt, not a direct common stock",
    ),
    name_rule(
        "depositary_shares",
        r"\bdepositary shares?\b",
        _R,
        "depositary shares of unclear type",
    ),
    name_rule(
        "dual_class_common",
        r"\bclass [a-z0-9]+ (?:common (?:stock|shares)|ordinary shares)\b",
        _I,
        "common stock class (each class is its own row)",
    ),
    name_rule(
        "common",
        r"\bcommon (?:stock|shares)\b|\bordinary shares\b",
        _I,
        "common stock",
    ),
)

_NO_RULE_REASON = "no eligibility rule matched (unknown security type)"


def _normalise(name: str) -> str:
    return " ".join(name.casefold().split())


def classify_listing(
    listing: Listing, rules: Sequence[Rule] = DEFAULT_RULES
) -> EligibilityResult:
    text = _normalise(listing.name)
    for rule in rules:
        if rule.matches(listing, text):
            return EligibilityResult(listing.symbol, rule.decision, rule.reason)
    return EligibilityResult(listing.symbol, _R, _NO_RULE_REASON)


def classify_listings(
    listings: Sequence[Listing], rules: Sequence[Rule] = DEFAULT_RULES
) -> tuple[EligibilityResult, ...]:
    """One result per listing, in input order."""
    return tuple(classify_listing(listing, rules) for listing in listings)
