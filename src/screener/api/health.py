"""Health routes and the probe interface that real checks plug into."""

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class State(StrEnum):
    READY = "ready"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


# Worst last: later entries win.
_SEVERITY = [State.READY, State.UNKNOWN, State.DEGRADED, State.UNAVAILABLE]


class HealthProbe(Protocol):
    name: str

    def check(self) -> State: ...


class UnknownProbe:
    """Placeholder until the real component exists (database #69, worker #67)."""

    def __init__(self, name: str) -> None:
        self.name = name

    def check(self) -> State:
        return State.UNKNOWN


def default_probes() -> list[HealthProbe]:
    return [UnknownProbe("database"), UnknownProbe("worker")]


class LiveResponse(BaseModel):
    status: str = "ok"


class ReadyResponse(BaseModel):
    status: State
    components: dict[str, State]


def worst(states: Sequence[State]) -> State:
    return max(states, key=_SEVERITY.index, default=State.READY)


def _run(probe: HealthProbe) -> State:
    try:
        return State(probe.check())
    except Exception:  # noqa: BLE001 - a failing probe is unavailable; never expose its error
        return State.UNAVAILABLE


def build_health_router(probes: Sequence[HealthProbe]) -> APIRouter:
    router = APIRouter(prefix="/health", tags=["health"])

    @router.get("/live", response_model=LiveResponse)
    def live() -> LiveResponse:
        return LiveResponse()

    @router.get("/ready", response_model=ReadyResponse, responses={503: {"model": ReadyResponse}})
    def ready() -> JSONResponse:
        components = {probe.name: _run(probe) for probe in probes}
        overall = worst(list(components.values()))
        body = ReadyResponse(status=overall, components=components)
        status = 503 if overall is State.UNAVAILABLE else 200
        return JSONResponse(body.model_dump(mode="json"), status_code=status)

    return router
