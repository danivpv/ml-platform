"""LocalJobRunner against a stub Docker client. No Docker engine is needed."""

import asyncio
from types import SimpleNamespace

import pytest
from docker.errors import NotFound

from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.exceptions import RunLaunchError, RunNotFoundError
from ml_platform.api.runtime.models.domain import JobType, RunState, Step
from ml_platform.api.runtime.services.job_runner import LocalJobRunner

TRAINING = Step(JobType.TRAINING, {"MODEL_NAME": "churn"})

TEMPLATE = SimpleNamespace(
    attrs={
        "Config": {
            "Image": "ml-platform/training",
            "Env": ["FEATURE_BUCKET=features", "MODEL_NAME=default"],
            "Labels": {"com.docker.compose.project": "ml-platform"},
        },
        "HostConfig": {
            "NetworkMode": "ml-platform_default",
            "Binds": ["/src/ml_platform:/app/ml_platform:ro"],
        },
    }
)


class _Containers:
    def __init__(self, existing: dict):
        self.existing = existing
        self.started: list[tuple[str, dict]] = []

    def get(self, name):
        if name not in self.existing:
            raise NotFound(name)
        return self.existing[name]

    def run(self, image, **kwargs):
        self.started.append((image, kwargs))
        return SimpleNamespace(id="run-1")


def _runner(existing: dict) -> LocalJobRunner:
    config = ApiConfig(
        training_container="mlplatform_training",
        inference_container="mlplatform_inference",
    )
    return LocalJobRunner(config, SimpleNamespace(containers=_Containers(existing)))


def test_submit_copies_the_job_container_with_the_step_params():
    runner = _runner({"mlplatform_training": TEMPLATE})

    assert asyncio.run(runner.submit([TRAINING])) == "run-1"

    [(image, run)] = runner.client.containers.started
    assert image == "ml-platform/training"
    assert run["environment"] == {"FEATURE_BUCKET": "features", "MODEL_NAME": "churn"}
    assert run["network"] == "ml-platform_default"
    assert run["volumes"] == ["/src/ml_platform:/app/ml_platform:ro"]
    assert run["labels"]["com.docker.compose.project"] == "ml-platform"
    assert run["labels"]["com.docker.compose.oneoff"] == "True"


def test_submit_without_the_job_container_fails():
    with pytest.raises(RunLaunchError, match="make up"):
        asyncio.run(_runner({}).submit([TRAINING]))


@pytest.mark.parametrize(
    "docker_state, state, reason",
    [
        ({"Status": "created"}, RunState.PENDING, None),
        ({"Status": "running"}, RunState.RUNNING, None),
        ({"Status": "exited", "ExitCode": 0, "Error": ""}, RunState.SUCCEEDED, None),
        (
            {"Status": "exited", "ExitCode": 1, "Error": ""},
            RunState.FAILED,
            "Exited with code 1",
        ),
        (
            {"Status": "dead", "ExitCode": 137, "Error": "OOM"},
            RunState.FAILED,
            "OOM",
        ),
    ],
)
def test_status_maps_docker_to_run_states(docker_state, state, reason):
    run = SimpleNamespace(attrs={"State": docker_state})

    status = asyncio.run(_runner({"run-1": run}).status("run-1"))

    assert (status.state, status.reason) == (state, reason)


def test_status_of_unknown_run():
    with pytest.raises(RunNotFoundError):
        asyncio.run(_runner({}).status("missing"))


def test_schedule_target_holds_the_step():
    assert _runner({}).schedule_target([TRAINING]) == {"steps": [TRAINING]}
