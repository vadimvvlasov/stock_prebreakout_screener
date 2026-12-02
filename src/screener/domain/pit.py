"""Immutable set of PIT labels with fixed combination rules."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from screener.domain.enums import PitLabel

Rule = Callable[[frozenset[PitLabel]], None]
_SEPARATOR = "|"


def _names(labels: Iterable[PitLabel]) -> str:
    return ", ".join(label.name for label in PitLabel if label in set(labels))


def _rule_not_empty(labels: frozenset[PitLabel]) -> None:
    if not labels:
        raise ValueError("PIT label set must not be empty")


def _rule_complete_is_exclusive(labels: frozenset[PitLabel]) -> None:
    if PitLabel.PIT_COMPLETE in labels and len(labels) > 1:
        raise ValueError(f"PIT_COMPLETE may only appear alone, got: {_names(labels)}")


def _rule_universe_labels_exclusive(labels: frozenset[PitLabel]) -> None:
    clash = {PitLabel.PIT_PARTIAL, PitLabel.SURVIVORSHIP_BIASED}
    if clash <= labels:
        raise ValueError(f"mutually exclusive PIT labels together: {_names(clash)}")


RULES: tuple[Rule, ...] = (
    _rule_not_empty,
    _rule_complete_is_exclusive,
    _rule_universe_labels_exclusive,
)


def _to_labels(items: Iterable[PitLabel]) -> frozenset[PitLabel]:
    if isinstance(items, str):
        raise TypeError("expected an iterable of PitLabel, got a string")
    labels = []
    for item in items:
        if not isinstance(item, PitLabel):
            raise TypeError(f"expected PitLabel, got {type(item).__name__}: {item!r}")
        labels.append(item)
    return frozenset(labels)


@dataclass(frozen=True, init=False)
class PitLabelSet:
    labels: frozenset[PitLabel]

    def __init__(self, labels: Iterable[PitLabel]) -> None:
        validated = _to_labels(labels)
        for rule in RULES:
            rule(validated)
        object.__setattr__(self, "labels", validated)

    def __iter__(self) -> Iterator[PitLabel]:
        return (label for label in PitLabel if label in self.labels)

    def __len__(self) -> int:
        return len(self.labels)

    def __contains__(self, item: object) -> bool:
        return item in self.labels

    def __str__(self) -> str:
        return _SEPARATOR.join(label.name for label in self)

    @classmethod
    def parse(cls, text: str) -> "PitLabelSet":
        if not isinstance(text, str):
            raise TypeError(f"expected str, got {type(text).__name__}")
        if text == "":
            raise ValueError("cannot parse an empty PIT label string")
        return cls(PitLabel(part) for part in text.split(_SEPARATOR))
