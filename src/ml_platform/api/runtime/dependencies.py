"""
Builds the services once at startup, from configuration, and exposes them to
routes as FastAPI dependencies.
"""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel.ext.asyncio.session import AsyncSession

from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.services.database import Database
from ml_platform.api.runtime.services.job_runner import (
    EcsJobRunner,
    JobRunner,
    LocalJobRunner,
)
from ml_platform.api.runtime.services.model_registry import ModelRegistry
from ml_platform.api.runtime.services.scheduler import (
    EventBridgeScheduler,
    LocalScheduler,
    Scheduler,
)


@dataclass
class Services:
    database: Database
    job_runner: JobRunner
    scheduler: Scheduler
    model_registry: ModelRegistry

    async def start(self) -> None:
        await self.job_runner.start()
        await self.scheduler.start()

    async def close(self) -> None:
        await self.scheduler.close()
        await self.job_runner.close()
        await self.database.close()


def create_services(config: ApiConfig) -> Services:
    job_runner: JobRunner
    scheduler: Scheduler
    database = Database(config.database_url)
    if config.job_backend == "local":
        job_runner = LocalJobRunner(config)
        scheduler = LocalScheduler(job_runner, database)
    else:
        job_runner, scheduler = EcsJobRunner(config), EventBridgeScheduler(config)

    return Services(
        database=database,
        job_runner=job_runner,
        scheduler=scheduler,
        model_registry=ModelRegistry(config.mlflow_tracking_uri),
    )


def _services(request: Request) -> Services:
    return request.app.state.services


async def get_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    async with _services(request).database.session() as session:
        yield session


def get_job_runner(request: Request) -> JobRunner:
    return _services(request).job_runner


def get_scheduler(request: Request) -> Scheduler:
    return _services(request).scheduler


def get_model_registry(request: Request) -> ModelRegistry:
    return _services(request).model_registry


SessionDep = Annotated[AsyncSession, Depends(get_session)]
JobRunnerDep = Annotated[JobRunner, Depends(get_job_runner)]
SchedulerDep = Annotated[Scheduler, Depends(get_scheduler)]
ModelRegistryDep = Annotated[ModelRegistry, Depends(get_model_registry)]
