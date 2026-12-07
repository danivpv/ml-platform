from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.commands.base import BaseDBCommand
from ml_platform.api.runtime.exceptions import (
    ChampionNotFoundError,
    ModelConflictError,
    ModelNotFoundError,
)
from ml_platform.api.runtime.models.domain import Step, schedule_name
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from ml_platform.api.runtime.schemas.ml_model import (
    MLModelCreateInput,
    MLModelRenameInput,
    MLModelUpdateScheduleInput,
)
from ml_platform.api.runtime.services.job_runner import JobRunner
from ml_platform.api.runtime.services.model_registry import ModelRegistry
from ml_platform.api.runtime.services.scheduler import Scheduler


class CreateMLModelCommand(BaseDBCommand):
    def __init__(self, session: AsyncSession):
        super().__init__(session)
        self.repo = MLModelRepository(session)

    async def _execute(self, model_in: MLModelCreateInput) -> MLModel:
        existing = await self.repo.get_by_name(model_in.model_name)
        if existing:
            raise ModelConflictError(model_name=model_in.model_name)
        return await self.repo.create(model_in)


class UpdateMLModelScheduleCommand(BaseDBCommand):
    def __init__(
        self,
        session: AsyncSession,
        runner: JobRunner,
        scheduler: Scheduler,
        registry: ModelRegistry,
    ):
        super().__init__(session)
        self.repo = MLModelRepository(session)
        self.runner = runner
        self.scheduler = scheduler
        self.registry = registry

    async def _execute(
        self, model_name: str, schedule_in: MLModelUpdateScheduleInput
    ) -> MLModel:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)

        name = schedule_name(model_name)
        if schedule_in.cron_schedule:
            # Never schedule a model that has nothing to serve
            if not await self.registry.has_champion(model_name):
                raise ChampionNotFoundError(model_name=model_name)
            target = self.runner.schedule_target([Step.inference(model)])
            await self.scheduler.upsert(name, schedule_in.cron_schedule, target)
        else:
            await self.scheduler.delete(name)

        model.cron_schedule = schedule_in.cron_schedule
        return await self.repo.update(model)


class RenameMLModelCommand(BaseDBCommand):
    """
    Renames a model in the catalog, in MLflow and in its schedule. The three
    share no transaction, so a failure puts MLflow and the schedule back and
    the database rolls back.
    """

    def __init__(
        self,
        session: AsyncSession,
        runner: JobRunner,
        scheduler: Scheduler,
        registry: ModelRegistry,
    ):
        super().__init__(session)
        self.repo = MLModelRepository(session)
        self.runner = runner
        self.scheduler = scheduler
        self.registry = registry

    async def _execute(self, model_name: str, rename_in: MLModelRenameInput) -> MLModel:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)
        new_name = rename_in.model_name
        if new_name == model_name:
            return model
        if await self.repo.get_by_name(new_name):
            raise ModelConflictError(model_name=new_name)

        old_schedule = schedule_name(model_name)
        new_schedule = schedule_name(new_name)

        renamed_in_mlflow = await self.registry.rename(model_name, new_name)
        model.model_name = new_name
        try:
            if model.cron_schedule:
                target = self.runner.schedule_target([Step.inference(model)])
                await self.scheduler.upsert(new_schedule, model.cron_schedule, target)
            model = await self.repo.update(model)
            # Commit inside the try, so a failed commit is undone in MLflow too
            await self.session.commit()
        except Exception:
            if renamed_in_mlflow:
                await self.registry.rename(new_name, model_name)
            await self.scheduler.delete(new_schedule)
            raise

        # The old schedule goes last, once the rename is committed
        await self.scheduler.delete(old_schedule)
        return model


class DeleteMLModelCommand(BaseDBCommand):
    """
    Soft-deletes a model and frees its name. Its MLflow registered model is
    renamed to a tombstone, so the history stays and a new model with the same
    name starts without the old versions or @champion.
    """

    def __init__(
        self, session: AsyncSession, scheduler: Scheduler, registry: ModelRegistry
    ):
        super().__init__(session)
        self.repo = MLModelRepository(session)
        self.scheduler = scheduler
        self.registry = registry

    async def _execute(self, model_name: str) -> None:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)

        tombstone = f"{model_name}--deleted-{model.id}"
        renamed_in_mlflow = await self.registry.rename(model_name, tombstone)
        model.is_active = False
        try:
            await self.repo.update(model)
            # Commit inside the try, so a failed commit is undone in MLflow too
            await self.session.commit()
        except Exception:
            if renamed_in_mlflow:
                await self.registry.rename(tombstone, model_name)
            raise

        # The schedule goes last, once the delete is committed
        await self.scheduler.delete(schedule_name(model_name))
