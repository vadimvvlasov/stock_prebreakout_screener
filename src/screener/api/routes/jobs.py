"""``GET /jobs/{job_id}`` and ``POST /jobs/{job_id}/cancel``."""

from fastapi import APIRouter

from screener.api.dependencies import Services
from screener.api.errors import ProblemDetail
from screener.api.schemas.jobs import JobOut

_PROBLEM = {"model": ProblemDetail}


def build_jobs_router() -> APIRouter:
    router = APIRouter(prefix="/jobs", tags=["jobs"])

    @router.get("/{job_id}", response_model=JobOut, responses={404: _PROBLEM, 503: _PROBLEM})
    def get_job(job_id: str, services: Services) -> JobOut:
        """Current job state. Reads only; never starts computation."""
        return JobOut.of(services.jobs.get(job_id))

    @router.post(
        "/{job_id}/cancel",
        response_model=JobOut,
        responses={404: _PROBLEM, 409: _PROBLEM, 503: _PROBLEM},
    )
    def cancel_job(job_id: str, services: Services) -> JobOut:
        """``queued``/``retrying`` -> ``cancelled``; ``running`` -> ``cancel_requested``
        (repeatable); a finished job is 409 ``JOB_NOT_CANCELLABLE``. No body."""
        return JobOut.of(services.jobs.cancel(job_id))

    return router
