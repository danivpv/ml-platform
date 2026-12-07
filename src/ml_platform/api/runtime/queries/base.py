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


class BaseQuery(ABC):
    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await self._execute(*args, **kwargs)
        except CatalogException:
            raise
        except Exception as e:
            logger.exception("Unexpected error in query execution")
            raise UpstreamServiceError(message=f"An upstream service failed: {str(e)}")

    @abstractmethod
    async def _execute(self, *args: Any, **kwargs: Any) -> Any:
        pass


class BaseDBQuery(BaseQuery):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        try:
            # Queries don't mutate state, so there is nothing to commit
            return await self._execute(*args, **kwargs)
        except CatalogException:
            raise
        except SQLAlchemyError as e:
            logger.exception("Database error during query execution")
            raise DatabaseError(message=f"A database error occurred: {str(e)}")
        except Exception as e:
            logger.exception("Unexpected error in DB query execution")
            raise UpstreamServiceError(message=f"An upstream service failed: {str(e)}")

    @abstractmethod
    async def _execute(self, *args: Any, **kwargs: Any) -> Any:
        pass
