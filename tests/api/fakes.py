"""In-memory JobRunner and Scheduler for route tests. Nothing is executed."""

import uuid
from collections.abc import Sequence

from sqlalchemy.exc import SQLAlchemyError

from ml_platform.api.runtime.exceptions import RunLaunchError, RunNotFoundError
from ml_platform.api.runtime.models.domain import RunState, Step
from ml_platform.api.runtime.schemas.run import RunGetOutput
from ml_platform.api.runtime.services.job_runner import JobRunner
from ml_platform.api.runtime.services.scheduler import Scheduler


class FailingCommitSession:
    """A database session whose commit fails."""

    async def commit(self):
        raise SQLAlchemyError("commit failed")

    async def rollback(self): ...


class FakeJobRunner(JobRunner):
    """
    Records runs and reports a chosen outcome.

    launch_error - if set, submit() fails with this reason
    outcome      - state every submitted run reports
    """

    def __init__(
        self,
        *,
        launch_error: str | None = None,
        outcome: RunState = RunState.SUCCEEDED,
    ):
        self.launch_error = launch_error
        self.outcome = outcome
        self.runs: dict[str, list[Step]] = {}

    async def submit(self, steps: Sequence[Step]) -> str:
        if self.launch_error:
            raise RunLaunchError(message=f"Failed to start run: {self.launch_error}")
        run_id = f"fake-{uuid.uuid4().hex}"
        self.runs[run_id] = list(steps)
        return run_id

    async def status(self, run_id: str) -> RunGetOutput:
        if run_id not in self.runs:
            raise RunNotFoundError(run_id=run_id)
        return RunGetOutput(
            run_id=run_id,
            state=self.outcome,
            reason="Fake run: nothing was executed",
        )

    def schedule_target(self, steps: Sequence[Step]) -> dict:
        return {"steps": [{"job": s.job, "params": dict(s.params)} for s in steps]}


class FakeScheduler(Scheduler):
    """Keeps schedules in memory. Nothing ever fires."""

    def __init__(self) -> None:
        self.schedules: dict[str, tuple[str, dict]] = {}

    async def upsert(self, name: str, cron_expression: str, target: dict) -> None:
        self.schedules[name] = (cron_expression, target)

    async def delete(self, name: str) -> None:
        self.schedules.pop(name, None)
