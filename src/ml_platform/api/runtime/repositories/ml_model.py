from typing import List, Optional

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.schemas.ml_model import MLModelCreateInput


class MLModelRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, model_in: MLModelCreateInput) -> MLModel:
        model = MLModel.model_validate(model_in)
        self.session.add(model)
        await self.session.flush()
        await self.session.refresh(model)
        return model

    async def get_all(self) -> List[MLModel]:
        result = await self.session.exec(
            select(MLModel).where(col(MLModel.is_active).is_(True))
        )
        return list(result.all())

    async def get_by_name(self, model_name: str) -> Optional[MLModel]:
        result = await self.session.exec(
            select(MLModel).where(
                MLModel.model_name == model_name, col(MLModel.is_active).is_(True)
            )
        )
        return result.one_or_none()

    async def get_scheduled(self) -> List[MLModel]:
        result = await self.session.exec(
            select(MLModel).where(
                col(MLModel.cron_schedule).is_not(None),
                col(MLModel.is_active).is_(True),
            )
        )
        return list(result.all())

    async def update(self, model: MLModel) -> MLModel:
        self.session.add(model)
        await self.session.flush()
        await self.session.refresh(model)
        return model
