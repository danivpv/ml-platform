from fastapi import APIRouter, status

from ml_platform.api.runtime.commands.ml_model import (
    CreateMLModelCommand,
    DeleteMLModelCommand,
    RenameMLModelCommand,
    UpdateMLModelScheduleCommand,
)
from ml_platform.api.runtime.dependencies import (
    JobRunnerDep,
    ModelRegistryDep,
    SchedulerDep,
    SessionDep,
)
from ml_platform.api.runtime.queries.ml_model import GetMLModelQuery, ListMLModelsQuery
from ml_platform.api.runtime.schemas.ml_model import (
    MLModelCreateInput,
    MLModelCreateOutput,
    MLModelGetOutput,
    MLModelListOutput,
    MLModelRenameInput,
    MLModelRenameOutput,
    MLModelUpdateScheduleInput,
    MLModelUpdateScheduleOutput,
)

router = APIRouter(tags=["models"])


@router.post(
    "/models", response_model=MLModelCreateOutput, status_code=status.HTTP_201_CREATED
)
async def register_model(model_in: MLModelCreateInput, session: SessionDep):
    """Register a new model in the catalog."""
    command = CreateMLModelCommand(session)
    return await command.execute(model_in)


@router.get("/models", response_model=MLModelListOutput)
async def list_models(session: SessionDep):
    """List all registered models."""
    query = ListMLModelsQuery(session)
    return await query.execute()


@router.get("/models/{model_name}", response_model=MLModelGetOutput)
async def get_model(model_name: str, session: SessionDep):
    """Get a registered model by name."""
    query = GetMLModelQuery(session)
    return await query.execute(model_name)


@router.patch("/models/{model_name}", response_model=MLModelRenameOutput)
async def rename_model(
    model_name: str,
    rename_in: MLModelRenameInput,
    session: SessionDep,
    runner: JobRunnerDep,
    scheduler: SchedulerDep,
    registry: ModelRegistryDep,
):
    """Rename a model, in the catalog, in MLflow and in its schedule."""
    command = RenameMLModelCommand(session, runner, scheduler, registry)
    return await command.execute(model_name, rename_in)


@router.delete("/models/{model_name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(
    model_name: str,
    session: SessionDep,
    scheduler: SchedulerDep,
    registry: ModelRegistryDep,
):
    """Delete a model. Its MLflow history is kept under a tombstone name."""
    command = DeleteMLModelCommand(session, scheduler, registry)
    await command.execute(model_name)


@router.post(
    "/models/{model_name}/schedule", response_model=MLModelUpdateScheduleOutput
)
async def update_schedule(
    model_name: str,
    schedule_in: MLModelUpdateScheduleInput,
    session: SessionDep,
    runner: JobRunnerDep,
    scheduler: SchedulerDep,
    registry: ModelRegistryDep,
):
    """
    Update a model's batch inference schedule.
    If cron_schedule is null, deletes the schedule.
    """
    command = UpdateMLModelScheduleCommand(session, runner, scheduler, registry)
    return await command.execute(model_name, schedule_in)
