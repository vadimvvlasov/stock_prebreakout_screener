"""Job resource (spec 7.1) and the 202 body of run creation (spec 7.3)."""

from enum import StrEnum

from pydantic import AwareDatetime, Field

from screener.api.paths import API_PREFIX
from screener.api.schemas.common import ApiModel, fraction
from screener.services.models import JobStatus, RunReceipt, RunType
from screener.services.ports import JobView


class ResourceType(StrEnum):
    SCREENER_RUN = "screener_run"
    BACKTEST_RUN = "backtest_run"


_RESOURCE = {
    RunType.SCREENER: (ResourceType.SCREENER_RUN, "screener-runs"),
    RunType.BACKTEST: (ResourceType.BACKTEST_RUN, "backtest-runs"),
}


def job_url(job_id: str) -> str:
    return f"{API_PREFIX}/jobs/{job_id}"


def run_url(run_type: RunType, run_id: str) -> str:
    return f"{API_PREFIX}/{_RESOURCE[run_type][1]}/{run_id}"


class ProgressOut(ApiModel):
    completed: int | None
    total: int | None
    unit: str | None
    fraction_done: float | None = Field(
        description=fraction("completed / total; null while the total is unknown or 0.")
    )


class JobResultOut(ApiModel):
    resource_type: ResourceType
    run_id: str
    url: str


class JobErrorOut(ApiModel):
    code: str = Field(description="Stable error code only; never a message.")


class JobOut(ApiModel):
    id: str
    type: RunType
    status: JobStatus
    params_hash: str
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    updated_at: AwareDatetime
    finished_at: AwareDatetime | None
    current_stage: str | None
    progress: ProgressOut
    heartbeat_at: AwareDatetime | None
    attempt: int
    max_attempts: int
    result: JobResultOut | None = Field(description="Set only when `succeeded`.")
    error: JobErrorOut | None = Field(description="Set only when `failed`.")
    cancellation_requested_at: AwareDatetime | None

    @classmethod
    def of(cls, job: JobView) -> "JobOut":
        total = job.progress_total
        done = (
            job.progress_completed / total
            if total and job.progress_completed is not None
            else None
        )
        succeeded = job.status is JobStatus.SUCCEEDED and job.result_run_id is not None
        failed = job.status is JobStatus.FAILED and job.error_code is not None
        return cls(
            id=job.id,
            type=job.type,
            status=job.status,
            params_hash=job.params_hash,
            created_at=job.created_at,
            started_at=job.started_at,
            updated_at=job.updated_at,
            finished_at=job.finished_at,
            current_stage=job.current_stage,
            progress=ProgressOut(
                completed=job.progress_completed,
                total=total,
                unit=job.progress_unit,
                fraction_done=done,
            ),
            heartbeat_at=job.heartbeat_at,
            attempt=job.attempt,
            max_attempts=job.max_attempts,
            result=JobResultOut(
                resource_type=_RESOURCE[job.type][0],
                run_id=job.result_run_id,
                url=run_url(job.type, job.result_run_id),
            )
            if succeeded
            else None,
            error=JobErrorOut(code=job.error_code) if failed else None,
            cancellation_requested_at=job.cancellation_requested_at,
        )


class RunCreatedOut(ApiModel):
    job_id: str
    run_id: str
    status: JobStatus
    status_url: str
    created_at: AwareDatetime

    @classmethod
    def of(cls, receipt: RunReceipt) -> "RunCreatedOut":
        return cls(
            job_id=receipt.job_id,
            run_id=receipt.run_id,
            status=receipt.status,
            status_url=job_url(receipt.job_id),
            created_at=receipt.created_at,
        )
