"""Walk-forward splitter (ADR-026). Pure: dates in, immutable folds out."""

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum


class WalkForwardMode(StrEnum):
    EXPANDING = "expanding"
    ROLLING = "rolling"


@dataclass(frozen=True)
class DateRange:
    """Inclusive calendar date range."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError(f"inverted range: {self}")

    def __str__(self) -> str:
        return f"[{self.start}..{self.end}]"

    def overlaps(self, other: "DateRange") -> bool:
        return self.start <= other.end and other.start <= self.end


@dataclass(frozen=True)
class Fold:
    train: DateRange
    validation: DateRange


@dataclass(frozen=True)
class WalkForwardConfig:
    start: date
    end: date
    oos_start: date
    fold_count: int
    step_days: int
    train_days: int
    validation_days: int
    gap_days: int
    mode: WalkForwardMode


@dataclass(frozen=True)
class WalkForwardSplit:
    folds: tuple[Fold, ...]
    oos: DateRange


def _validate_config(c: WalkForwardConfig) -> None:
    if not isinstance(c.mode, WalkForwardMode):
        raise TypeError(f"mode must be WalkForwardMode, got {c.mode!r}")
    for name in ("fold_count", "step_days", "train_days", "validation_days"):
        if getattr(c, name) < 1:
            raise ValueError(f"{name} must be >= 1, got {getattr(c, name)}")
    if c.gap_days < 0:
        raise ValueError(f"gap_days must be >= 0, got {c.gap_days}")
    if c.step_days < c.validation_days:
        raise ValueError(
            f"step_days {c.step_days} < validation_days {c.validation_days}: "
            "validation ranges would overlap"
        )
    if c.start > c.end:
        raise ValueError(f"inverted overall range: [{c.start}..{c.end}]")
    if not c.start < c.oos_start <= c.end:
        raise ValueError(
            f"oos_start {c.oos_start} must be after start {c.start} "
            f"and not after end {c.end}"
        )


def _build_fold(c: WalkForwardConfig, index: int) -> Fold:
    one = timedelta(days=1)
    train_end = c.start + timedelta(days=c.train_days - 1 + index * c.step_days)
    if c.mode is WalkForwardMode.EXPANDING:
        train_start = c.start
    else:
        train_start = train_end - timedelta(days=c.train_days - 1)
    val_start = train_end + timedelta(days=c.gap_days) + one
    val_end = val_start + timedelta(days=c.validation_days - 1)
    return Fold(DateRange(train_start, train_end), DateRange(val_start, val_end))


def split_walk_forward(config: WalkForwardConfig) -> WalkForwardSplit:
    """Build folds and the OOS range; raise ValueError on any inconsistency."""
    _validate_config(config)
    oos = DateRange(config.oos_start, config.end)
    folds = tuple(_build_fold(config, i) for i in range(config.fold_count))
    overall = DateRange(config.start, config.end)
    for i, fold in enumerate(folds):
        for label, rng in (("train", fold.train), ("validation", fold.validation)):
            if rng.start < overall.start:
                raise ValueError(f"fold {i} {label} {rng} starts before {overall}")
            if rng.overlaps(oos) or rng.end > oos.start:
                raise ValueError(f"fold {i} {label} {rng} touches OOS {oos}")
    for i in range(1, len(folds)):
        if folds[i - 1].validation.overlaps(folds[i].validation):
            raise ValueError(
                f"fold {i - 1} validation {folds[i - 1].validation} overlaps "
                f"fold {i} validation {folds[i].validation}"
            )
    return WalkForwardSplit(folds=folds, oos=oos)
