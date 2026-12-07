from fastapi import APIRouter, status

from ml_platform.api.runtime.commands.run import (
    TriggerInferenceCommand,
    TriggerTrainingCommand,
)
from ml_platform.api.runtime.dependencies import JobRunnerDep, SessionDep
from ml_platform.api.runtime.queries.run import GetRunQuery
from ml_platform.api.runtime.schemas.run import (
    InferenceTriggerOutput,
    RunGetOutput,
    TrainingTriggerOutput,
)

router = APIRouter(tags=["runs"])


@router.post(
    "/models/{model_name}/train",
    response_model=TrainingTriggerOutput,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_training(
    model_name: str,
    session: SessionDep,
    runner: JobRunnerDep,
):
    """Start an asynchronous training run."""
    command = TriggerTrainingCommand(session, runner)
    return await command.execute(model_name)


@router.post(
    "/models/{model_name}/predict",
    response_model=InferenceTriggerOutput,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger_inference(
    model_name: str,
    session: SessionDep,
    runner: JobRunnerDep,
):
    """Start an asynchronous batch inference run."""
    command = TriggerInferenceCommand(session, runner)
    return await command.execute(model_name)


@router.get("/runs/{run_id:path}", response_model=RunGetOutput)
async def get_run(run_id: str, runner: JobRunnerDep):
    """Get the current state of a run."""
    query = GetRunQuery(runner)
    return await query.execute(run_id)
