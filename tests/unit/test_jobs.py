"""Offline validation of job and schedule boundaries; no fake execution evidence."""

import pytest
from pydantic import ValidationError

from seo_optimus_backend.jobs.schemas import CheckpointInput, ScheduleInput


@pytest.mark.parametrize(
    "data",
    [
        {"units": 0},
        {"units": 10001},
        {"units": True},
        {"batch_size": 101},
        {"type": "cms.publish"},
        {"type": "llm"},
        {"synthetic": False},
        {"project_id": "untrusted"},
        {"deadline_at": "2026-12-07T00:00:00"},
        {"shell": "echo forbidden"},
    ],
)
def test_job_payload_rejects_unsafe_or_unbounded_input(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CheckpointInput.model_validate(data)


def test_no_default_job_deadline_and_explicit_synthetic() -> None:
    job = CheckpointInput()
    assert job.deadline_at is None and job.synthetic is True


@pytest.mark.parametrize(
    "patch",
    [
        {"timezone": "Invalid/Zone"},
        {"interval_seconds": 0},
        {"enabled": "true"},
        {"next_run_at": "2026-12-07T00:00:00"},
    ],
)
def test_schedule_is_bounded_and_timezone_aware(patch: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ScheduleInput.model_validate(
            {
                "job": {},
                "interval_seconds": 60,
                "next_run_at": "2026-12-07T00:00:00Z",
                **patch,
            }
        )
