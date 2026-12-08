"""Run handler protocol, run context, progress and the handler registry."""

from dataclasses import dataclass
from typing import Protocol

from screener.services.errors import (
    DuplicateRegistrationError,
    InvalidProgressError,
    RunHandlerNotAvailableError,
    SyntheticHandlerError,
)
from screener.services.models import ResultRef, RunRequest, RunType


class RunCancelled(Exception):
    """Signal raised inside a handler when cancellation was requested."""


@dataclass(frozen=True)
class Progress:
    """Real progress only. ``total`` is ``None`` when unknown; no percentage."""

    completed: int
    total: int | None
    unit: str

    def __post_init__(self) -> None:
        if not self._valid():
            raise InvalidProgressError

    def _valid(self) -> bool:
        if not isinstance(self.unit, str) or not self.unit.strip():
            return False
        if not _is_count(self.completed) or self.completed < 0:
            return False
        if self.total is None:
            return True
        return _is_count(self.total) and self.total >= self.completed


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class RunContext(Protocol):
    @property
    def job_id(self) -> str:
        """Stable across retries: key published results by it (at-least-once)."""
        ...

    @property
    def attempt(self) -> int: ...

    def report_progress(self, completed: int, total: int | None, unit: str) -> None: ...

    def heartbeat(self) -> None: ...

    def is_cancel_requested(self) -> bool: ...


def raise_if_cancelled(ctx: RunContext) -> None:
    if ctx.is_cancel_requested():
        raise RunCancelled


class RunHandler(Protocol):
    synthetic: bool

    def execute(self, params: RunRequest, ctx: RunContext) -> ResultRef: ...


class HandlerRegistry:
    """Maps run type to handler. Starts empty; refuses synthetic handlers."""

    def __init__(self) -> None:
        self._handlers: dict[RunType, RunHandler] = {}

    def register(self, run_type: RunType, handler: RunHandler) -> None:
        self._admit(handler)
        if run_type in self._handlers:
            raise DuplicateRegistrationError
        self._handlers[run_type] = handler

    def _admit(self, handler: RunHandler) -> None:
        if handler.synthetic:
            raise SyntheticHandlerError

    def has(self, run_type: RunType) -> bool:
        return run_type in self._handlers

    def get(self, run_type: RunType) -> RunHandler:
        try:
            return self._handlers[run_type]
        except KeyError:
            raise RunHandlerNotAvailableError from None


def build_production_handler_registry(
    handlers: dict[RunType, RunHandler] | None = None,
) -> HandlerRegistry:
    registry = HandlerRegistry()
    for run_type, handler in (handlers or {}).items():
        registry.register(run_type, handler)
    return registry
