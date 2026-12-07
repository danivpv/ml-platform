"""EcsJobRunner. No AWS calls: the ECS client is stubbed."""

import asyncio
import json

import pytest
from botocore.stub import ANY

from ml_platform.api.runtime.exceptions import RunLaunchError, RunNotFoundError
from ml_platform.api.runtime.models.domain import JobType, RunState, Step
from ml_platform.api.runtime.services.job_runner import EcsJobRunner

TRAINING = Step(JobType.TRAINING, {"MODEL_NAME": "churn"})
INFERENCE = Step(JobType.INFERENCE, {"MODEL_NAME": "churn", "FEATURE_REFS": "v:a"})


async def _started(runner, call):
    await runner.start()
    try:
        return await call(runner)
    finally:
        await runner.close()


@pytest.fixture()
def call_ecs(call_aws, ecs_config):
    def run(operation, response, call, expected_params=None):
        return call_aws(
            "ecs",
            lambda stubber: stubber.add_response(operation, response, expected_params),
            lambda session: _started(EcsJobRunner(ecs_config, session), call),
        )

    return run


@pytest.mark.parametrize(
    "step, definition, group, container",
    [
        (TRAINING, "train-def", "sg-train", "training"),
        (INFERENCE, None, "sg-infer", "inference"),
    ],
)
def test_submit_targets_the_job(
    call_ecs, ecs_config, step, definition, group, container
):
    expected = {
        "cluster": "cluster",
        "taskDefinition": definition or ecs_config.inference_task_arn,
        "launchType": "FARGATE",
        "networkConfiguration": {
            "awsvpcConfiguration": {
                "subnets": ["subnet-a", "subnet-b"],
                "securityGroups": [group],
                "assignPublicIp": "DISABLED",
            }
        },
        "overrides": {
            "containerOverrides": [
                {
                    "name": container,
                    "environment": [
                        {"name": k, "value": v} for k, v in step.params.items()
                    ],
                }
            ]
        },
        "propagateTags": "TASK_DEFINITION",
    }

    run_id = call_ecs(
        "run_task",
        {"tasks": [{"taskArn": "arn:task/1"}]},
        lambda runner: runner.submit([step]),
        expected,
    )

    assert run_id == "arn:task/1"


def test_submit_raises_when_no_task_starts(call_ecs):
    with pytest.raises(RunLaunchError, match="CAPACITY"):
        call_ecs(
            "run_task",
            {"tasks": [], "failures": [{"reason": "CAPACITY"}]},
            lambda runner: runner.submit([TRAINING]),
        )


@pytest.mark.parametrize("steps", [[], [TRAINING, INFERENCE]])
def test_ecs_runs_exactly_one_step(ecs_config, steps):
    with pytest.raises(RunLaunchError, match="one step"):
        asyncio.run(EcsJobRunner(ecs_config).submit(steps))


@pytest.mark.parametrize(
    "last_status, exit_code, state",
    [
        ("PROVISIONING", None, RunState.PENDING),
        ("RUNNING", None, RunState.RUNNING),
        ("DEPROVISIONING", 0, RunState.RUNNING),
        ("STOPPED", 0, RunState.SUCCEEDED),
        ("STOPPED", 1, RunState.FAILED),
        ("STOPPED", None, RunState.FAILED),
    ],
)
def test_status_maps_ecs_to_run_states(call_ecs, last_status, exit_code, state):
    container = {} if exit_code is None else {"exitCode": exit_code}
    task = {
        "taskArn": "arn:task/1",
        "lastStatus": last_status,
        "containers": [container],
    }

    result = call_ecs(
        "describe_tasks",
        {"tasks": [task]},
        lambda runner: runner.status("arn:task/1"),
        {"cluster": "cluster", "tasks": ANY},
    )

    assert result.state == state


def test_status_of_unknown_run(call_ecs):
    with pytest.raises(RunNotFoundError):
        call_ecs(
            "describe_tasks",
            {"tasks": []},
            lambda runner: runner.status("missing"),
        )


def test_schedule_target_overrides_the_inference_container(ecs_config):
    target = EcsJobRunner(ecs_config).schedule_target([INFERENCE])

    assert target["EcsParameters"]["LaunchType"] == "FARGATE"
    assert target["EcsParameters"]["PropagateTags"] == "TASK_DEFINITION"
    network = target["EcsParameters"]["NetworkConfiguration"]["awsvpcConfiguration"]
    assert network["AssignPublicIp"] == "DISABLED"
    # The override is an ECS TaskOverride document: camelCase keys
    override = json.loads(target["Input"])["containerOverrides"][0]
    assert override["name"] == "inference"
    assert {"name": "FEATURE_REFS", "value": "v:a"} in override["environment"]


def test_schedule_target_for_training(ecs_config):
    target = EcsJobRunner(ecs_config).schedule_target([TRAINING])

    assert target["EcsParameters"]["TaskDefinitionArn"] == ecs_config.training_task_arn
    override = json.loads(target["Input"])["containerOverrides"][0]
    assert override["name"] == "training"
