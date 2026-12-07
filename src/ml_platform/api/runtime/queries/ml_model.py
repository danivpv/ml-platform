from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.exceptions import ModelNotFoundError
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.queries.base import BaseDBQuery
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository


class GetMLModelQuery(BaseDBQuery):
    def __init__(self, session: AsyncSession):
        super().__init__(session)
        self.repo = MLModelRepository(session)

    async def _execute(self, model_name: str) -> MLModel:
        model = await self.repo.get_by_name(model_name)
        if not model:
            raise ModelNotFoundError(model_name=model_name)
        return model


class ListMLModelsQuery(BaseDBQuery):
    def __init__(self, session: AsyncSession):
        super().__init__(session)
        self.repo = MLModelRepository(session)

    async def _execute(self) -> list[MLModel]:
        return await self.repo.get_all()
