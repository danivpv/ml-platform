"""EventBridgeScheduler. The scheduler client is stubbed."""

import pytest

from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.exceptions import InvalidScheduleError
from ml_platform.api.runtime.models.domain import JobType, Step
from ml_platform.api.runtime.services.job_runner import EcsJobRunner
from ml_platform.api.runtime.services.scheduler import EventBridgeScheduler

GROUP = "ml-platform-dev"
CONFIG = ApiConfig(schedule_group=GROUP)
ARN = {"ScheduleArn": f"arn:aws:scheduler:us-east-1:123456789012:schedule/{GROUP}/n"}


def _request(target):
    return {
        "Name": "nightly",
        "GroupName": GROUP,
        "ScheduleExpression": "rate(1 day)",
        "ScheduleExpressionTimezone": "UTC",
        "State": "ENABLED",
        "FlexibleTimeWindow": {"Mode": "OFF"},
        "Target": target,
    }


def _started(call):
    """Runs `call(scheduler)` with its client open, as the app starts it."""

    async def run(session):
        scheduler = EventBridgeScheduler(CONFIG, session)
        await scheduler.start()
        try:
            return await call(scheduler)
        finally:
            await scheduler.close()

    return run


def _upsert(target):
    return _started(lambda s: s.upsert("nightly", "rate(1 day)", target))


def test_upsert_creates_a_missing_schedule_from_an_ecs_target(call_aws, ecs_config):
    # The stub validates the runner's target against the real Scheduler API model
    target = EcsJobRunner(ecs_config).schedule_target(
        [Step(JobType.INFERENCE, {"MODEL_NAME": "churn"})]
    )

    def arrange(stubber):
        stubber.add_client_error(
            "get_schedule",
            "ResourceNotFoundException",
            expected_params={"Name": "nightly", "GroupName": GROUP},
        )
        stubber.add_response("create_schedule", ARN, _request(target))

    call_aws("scheduler", arrange, _upsert(target))


def test_upsert_updates_an_existing_schedule(call_aws):
    target = {
        "Arn": "arn:aws:ecs:us-east-1:123456789012:cluster/c",
        "RoleArn": "arn:aws:iam::123456789012:role/scheduler",
    }

    def arrange(stubber):
        stubber.add_response(
            "get_schedule",
            {"Name": "nightly"},
            {"Name": "nightly", "GroupName": GROUP},
        )
        stubber.add_response("update_schedule", ARN, _request(target))

    call_aws("scheduler", arrange, _upsert(target))


def test_upsert_rejects_what_the_local_scheduler_rejects(call_aws):
    upsert = _started(lambda s: s.upsert("nightly", "rate(0 minutes)", {}))
    with pytest.raises(InvalidScheduleError):
        call_aws("scheduler", lambda stubber: None, upsert)


def test_deleting_a_missing_schedule_is_not_an_error(call_aws):
    call_aws(
        "scheduler",
        lambda stubber: stubber.add_client_error(
            "delete_schedule",
            "ResourceNotFoundException",
            expected_params={"Name": "nightly", "GroupName": GROUP},
        ),
        _started(lambda s: s.delete("nightly")),
    )
