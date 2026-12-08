"""Registries of rule-set and execution-model versions.

Production code registers nothing: there are no built-in rules or cost models
(real content is #157). Entries are immutable by id: no replace, no overwrite.
"""

from dataclasses import dataclass

from screener.services.errors import (
    DuplicateRegistrationError,
    ExecutionModelNotFoundError,
    RuleVersionNotFoundError,
    ServiceError,
)


@dataclass(frozen=True)
class RuleSetVersion:
    version_id: str


@dataclass(frozen=True)
class ExecutionModelVersion:
    version_id: str


class _Registry[T]:
    not_found: type[ServiceError] = ServiceError

    def __init__(self) -> None:
        self._entries: dict[str, T] = {}

    def register(self, version_id: str, entry: T) -> None:
        if version_id in self._entries:
            raise DuplicateRegistrationError
        self._entries[version_id] = entry

    def get(self, version_id: str) -> T:
        try:
            return self._entries[version_id]
        except KeyError:
            raise self.not_found from None

    def __contains__(self, version_id: object) -> bool:
        return version_id in self._entries


class RuleSetRegistry(_Registry[RuleSetVersion]):
    not_found = RuleVersionNotFoundError


class ExecutionModelRegistry(_Registry[ExecutionModelVersion]):
    not_found = ExecutionModelNotFoundError
