from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.commands.base import BaseDBCommand
from ml_platform.api.runtime.exceptions import ModelNotFoundError
from ml_platform.api.runtime.models.domain import Step
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from ml_platform.api.runtime.schemas.run import (
    InferenceTriggerOutput,
    TrainingTriggerOutput,
)
from ml_platform.api.runtime.services.job_runner import JobRunner


class TriggerTrainingCommand(BaseDBCommand):
    def __init__(self, session: AsyncSession, runner: JobRunner):
        super().__init__(session)
        self.repo = MLModelRepository(session)
        self.runner = runner

    async def _execute(self, model_name: str) -> TrainingTriggerOutput:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)

        run_id = await self.runner.submit([Step.training(model)])
        return TrainingTriggerOutput(run_id=run_id)


class TriggerInferenceCommand(BaseDBCommand):
    def __init__(self, session: AsyncSession, runner: JobRunner):
        super().__init__(session)
        self.repo = MLModelRepository(session)
        self.runner = runner

    async def _execute(self, model_name: str) -> InferenceTriggerOutput:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)

        run_id = await self.runner.submit([Step.inference(model)])
        return InferenceTriggerOutput(run_id=run_id)
