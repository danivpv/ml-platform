"""
Job execution behind one interface, so the API does not care where a run happens.

  EcsJobRunner   - Fargate (deployed environments)
  LocalJobRunner - containers on the local Docker engine (docker compose)
"""

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack

import aioboto3
import docker
from docker.errors import NotFound

from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.exceptions import RunLaunchError, RunNotFoundError
from ml_platform.api.runtime.models.domain import JobType, RunState, Step
from ml_platform.api.runtime.schemas.run import RunGetOutput


class JobRunner(ABC):
    """Runs a sequence of steps, now or from a schedule."""

    @abstractmethod
    async def submit(self, steps: Sequence[Step]) -> str:
        """Start a run and return its id. Raises RunLaunchError if it cannot start."""

    @abstractmethod
    async def status(self, run_id: str) -> RunGetOutput:
        """Raises RunNotFoundError if the run is unknown."""

    @abstractmethod
    def schedule_target(self, steps: Sequence[Step]) -> dict:
        """What a Scheduler must invoke to run these steps."""

    async def start(self) -> None:
        """Prepare the runner when the app starts. Nothing by default."""

    async def close(self) -> None:
        """Release what the runner holds. Nothing by default."""


def _only_step(steps: Sequence[Step]) -> Step:
    """Several steps need an orchestrator, which would be another JobRunner."""
    if len(steps) != 1:
        raise RunLaunchError(message=f"Runs one step at a time, got {len(steps)}")
    return steps[0]


class EcsJobRunner(JobRunner):
    """
    Runs one step as a one-off Fargate task. The run id is the task ARN.
    """

    _PENDING = {"PROVISIONING", "PENDING", "ACTIVATING"}

    def __init__(self, config: ApiConfig, session: aioboto3.Session | None = None):
        self.config = config
        self.session = session or aioboto3.Session(region_name=config.aws_region)
        self.clients = AsyncExitStack()

    async def start(self) -> None:
        self.ecs = await self.clients.enter_async_context(self.session.client("ecs"))

    async def close(self) -> None:
        await self.clients.aclose()

    def _task(self, job: JobType) -> tuple[str, str, str]:
        match job:
            case JobType.TRAINING:
                return (
                    self.config.training_task_arn,
                    self.config.training_sg_id,
                    self.config.training_container,
                )
            case JobType.INFERENCE:
                return (
                    self.config.inference_task_arn,
                    self.config.inference_sg_id,
                    self.config.inference_container,
                )

    def _subnets(self) -> list[str]:
        return [s.strip() for s in self.config.private_subnets.split(",") if s.strip()]

    def _overrides(self, container: str, params: Mapping[str, str]) -> dict:
        """An ECS TaskOverride document. Its keys are camelCase everywhere."""
        return {
            "containerOverrides": [
                {
                    "name": container,
                    "environment": [{"name": k, "value": v} for k, v in params.items()],
                }
            ]
        }

    async def submit(self, steps: Sequence[Step]) -> str:
        step = _only_step(steps)
        task_definition, security_group, container = self._task(step.job)

        response = await self.ecs.run_task(
            cluster=self.config.ecs_cluster_name,
            taskDefinition=task_definition,
            launchType="FARGATE",
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": self._subnets(),
                    "securityGroups": [security_group],
                    "assignPublicIp": "DISABLED",
                }
            },
            overrides=self._overrides(container, step.params),
            # The task carries the stage's tags, so its cost is allocated
            propagateTags="TASK_DEFINITION",
        )

        if not response.get("tasks"):
            failures = response.get("failures", [])
            raise RunLaunchError(message=f"Failed to start {step.job} task: {failures}")

        return response["tasks"][0]["taskArn"]

    async def status(self, run_id: str) -> RunGetOutput:
        response = await self.ecs.describe_tasks(
            cluster=self.config.ecs_cluster_name,
            tasks=[run_id],
        )

        if not response.get("tasks"):
            raise RunNotFoundError(run_id=run_id)

        task = response["tasks"][0]
        containers = task.get("containers", [])
        exit_code = containers[0].get("exitCode") if containers else None

        if task["lastStatus"] in self._PENDING:
            state = RunState.PENDING
        elif task["lastStatus"] != "STOPPED":
            state = RunState.RUNNING
        elif exit_code == 0:
            state = RunState.SUCCEEDED
        else:
            # Includes tasks that stopped before the container ever started
            state = RunState.FAILED

        return RunGetOutput(
            run_id=task["taskArn"], state=state, reason=task.get("stoppedReason")
        )

    def schedule_target(self, steps: Sequence[Step]) -> dict:
        step = _only_step(steps)
        task_definition, security_group, container = self._task(step.job)

        return {
            "Arn": self.config.ecs_cluster_arn,
            "RoleArn": self.config.scheduler_role_arn,
            "EcsParameters": {
                "TaskDefinitionArn": task_definition,
                "TaskCount": 1,
                "LaunchType": "FARGATE",
                "PropagateTags": "TASK_DEFINITION",
                "NetworkConfiguration": {
                    "awsvpcConfiguration": {
                        "Subnets": self._subnets(),
                        "SecurityGroups": [security_group],
                        "AssignPublicIp": "DISABLED",
                    }
                },
            },
            "Input": json.dumps(self._overrides(container, step.params)),
        }


class LocalJobRunner(JobRunner):
    """
    Runs one step as a container on the local Docker engine. The run id is the
    container id.

    Compose creates one stopped container per job, which plays the part of the
    ECS task definition. A run copies its image, environment, network and
    mounts, and adds the step's params, as ECS overrides do.
    """

    _RUNNING = {"running", "restarting", "paused"}

    def __init__(self, config: ApiConfig, client: docker.DockerClient | None = None):
        self.config = config
        self.client = client or docker.from_env()

    def _template(self, job: JobType) -> str:
        match job:
            case JobType.TRAINING:
                return self.config.training_container
            case JobType.INFERENCE:
                return self.config.inference_container

    async def submit(self, steps: Sequence[Step]) -> str:
        step = _only_step(steps)
        # The Docker SDK blocks, so it runs outside the event loop
        return await asyncio.to_thread(self._start, step)

    def _start(self, step: Step) -> str:
        name = self._template(step.job)
        try:
            template = self.client.containers.get(name)
        except NotFound:
            raise RunLaunchError(
                message=f"Container {name} not found. Start the platform with `make up`."
            )

        config = template.attrs["Config"]
        environment = dict(var.split("=", 1) for var in config["Env"])
        container = self.client.containers.run(
            config["Image"],
            environment=environment | dict(step.params),
            network=template.attrs["HostConfig"]["NetworkMode"],
            volumes=template.attrs["HostConfig"]["Binds"] or [],
            labels=config["Labels"] | {"com.docker.compose.oneoff": "True"},
            detach=True,
        )
        return container.id

    async def status(self, run_id: str) -> RunGetOutput:
        return await asyncio.to_thread(self._status, run_id)

    def _status(self, run_id: str) -> RunGetOutput:
        try:
            container = self.client.containers.get(run_id)
        except NotFound:
            raise RunNotFoundError(run_id=run_id)

        state = container.attrs["State"]
        if state["Status"] == "created":
            return RunGetOutput(run_id=run_id, state=RunState.PENDING)
        if state["Status"] in self._RUNNING:
            return RunGetOutput(run_id=run_id, state=RunState.RUNNING)
        if state["ExitCode"] == 0:
            return RunGetOutput(run_id=run_id, state=RunState.SUCCEEDED)
        return RunGetOutput(
            run_id=run_id,
            state=RunState.FAILED,
            reason=state["Error"] or f"Exited with code {state['ExitCode']}",
        )

    def schedule_target(self, steps: Sequence[Step]) -> dict:
        return {"steps": [_only_step(steps)]}
