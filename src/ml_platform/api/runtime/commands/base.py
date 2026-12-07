import logging
from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.exceptions import (
    CatalogException,
    DatabaseError,
    UpstreamServiceError,
)

logger = logging.getLogger(__name__)


class BaseCommand(ABC):
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await self._execute(*args, **kwargs)
        except CatalogException:
            raise
        except Exception as e:
            logger.exception("Unexpected error in command execution")
            raise UpstreamServiceError(message=f"An upstream service failed: {str(e)}")

    @abstractmethod
    async def _execute(self, *args: Any, **kwargs: Any) -> Any:
        pass


class BaseDBCommand(BaseCommand):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        try:
            result = await self._execute(*args, **kwargs)
            await self.session.commit()
            return result
        except CatalogException:
            await self.session.rollback()
            raise
        except SQLAlchemyError as e:
            await self.session.rollback()
            logger.exception("Database error during command execution")
            raise DatabaseError(message=f"A database error occurred: {str(e)}")
        except Exception as e:
            await self.session.rollback()
            logger.exception("Unexpected error in DB command execution")
            raise UpstreamServiceError(message=f"An upstream service failed: {str(e)}")

    @abstractmethod
    async def _execute(self, *args: Any, **kwargs: Any) -> Any:
        pass
