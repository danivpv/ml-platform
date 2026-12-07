"""
Cron schedules behind one interface. A scheduler does not know what it triggers:
the JobRunner supplies the target.

  EventBridgeScheduler - EventBridge Scheduler via aioboto3
  LocalScheduler       - background tasks in the API process (docker compose)
"""

import asyncio
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AsyncExitStack
from datetime import datetime, timedelta, timezone

import aioboto3
from cronsim import CronSim, CronSimError

from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.exceptions import InvalidScheduleError
from ml_platform.api.runtime.models.domain import Step, schedule_name
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from ml_platform.api.runtime.services.database import Database
from ml_platform.api.runtime.services.job_runner import JobRunner

logger = logging.getLogger(__name__)


class Scheduler(ABC):
    """Manages named cron schedules."""

    @abstractmethod
    async def upsert(self, name: str, cron_expression: str, target: dict) -> None:
        """Create or replace the schedule."""

    @abstractmethod
    async def delete(self, name: str) -> None:
        """Remove the schedule. A missing schedule is not an error."""

    async def start(self) -> None:
        """Prepare the scheduler when the app starts. Nothing by default."""

    async def close(self) -> None:
        """Release what the scheduler holds. Nothing by default."""


class EventBridgeScheduler(Scheduler):
    def __init__(self, config: ApiConfig, session: aioboto3.Session | None = None):
        self.session = session or aioboto3.Session(region_name=config.aws_region)
        self.group = config.schedule_group
        self.clients = AsyncExitStack()

    async def start(self) -> None:
        self.client = await self.clients.enter_async_context(
            self.session.client("scheduler")
        )

    async def close(self) -> None:
        await self.clients.aclose()

    async def upsert(self, name: str, cron_expression: str, target: dict) -> None:
        parse_schedule(cron_expression)
        request = {
            "Name": name,
            "GroupName": self.group,
            "ScheduleExpression": cron_expression,
            "ScheduleExpressionTimezone": "UTC",
            "State": "ENABLED",
            "FlexibleTimeWindow": {"Mode": "OFF"},
            "Target": target,
        }
        try:
            await self.client.get_schedule(Name=name, GroupName=self.group)
            exists = True
        except self.client.exceptions.ResourceNotFoundException:
            exists = False

        if exists:
            logger.info(f"Updating schedule {name}")
            await self.client.update_schedule(**request)
        else:
            logger.info(f"Creating schedule {name}")
            await self.client.create_schedule(**request)

    async def delete(self, name: str) -> None:
        try:
            await self.client.delete_schedule(Name=name, GroupName=self.group)
            logger.info(f"Deleted schedule {name}")
        except self.client.exceptions.ResourceNotFoundException:
            logger.info(f"Schedule {name} does not exist, nothing to delete")


def parse_schedule(expression: str) -> Callable[[datetime], datetime]:
    """
    The function giving the first fire time after a moment, for an EventBridge
    `rate(value unit)` or `cron(minutes hours day month weekday year)` expression.
    Both schedulers accept only what both can run, so a schedule that works
    locally works on AWS. Raises InvalidScheduleError for anything else,
    including one-time `at(...)` and a year other than `*`.
    """
    if rate := re.fullmatch(r"rate\((\d+) (minute|hour|day)(s?)\)", expression):
        value, unit, plural = int(rate[1]), rate[2], rate[3]
        # EventBridge wants `1 day` and `2 days`
        if value < 1 or (value > 1) != bool(plural):
            raise InvalidScheduleError(expression=expression)
        interval = timedelta(**{f"{unit}s": value})
        return lambda moment: moment + interval

    cron = re.fullmatch(r"cron\((.+)\)", expression)
    fields = cron.group(1).split() if cron else []
    if len(fields) != 6 or fields[5] != "*":
        raise InvalidScheduleError(expression=expression)
    minutes, hours, day, month, weekday, _ = fields
    # EventBridge needs `?` in exactly one of day-of-month and day-of-week
    if (day == "?") == (weekday == "?"):
        raise InvalidScheduleError(expression=expression)
    # EventBridge numbers weekdays 1-7 from Sunday, standard cron 0-6
    weekday = re.sub(r"(?<![#/])\d", lambda d: str(int(d[0]) - 1), weekday)
    # Standard cron has no `?` for "any day"
    standard = " ".join([minutes, hours, day, month, weekday]).replace("?", "*")
    try:
        CronSim(standard, datetime.now(timezone.utc))
    except CronSimError:
        raise InvalidScheduleError(expression=expression)
    return lambda moment: next(CronSim(standard, moment))


class LocalScheduler(Scheduler):
    """
    Fires each schedule from a background task in the API process. Times are UTC,
    like the EventBridge schedules. Schedules live in memory, so start() reloads
    them from the catalog.
    """

    def __init__(self, runner: JobRunner, database: Database):
        self.runner = runner
        self.database = database
        self.tasks: dict[str, asyncio.Task] = {}

    async def start(self) -> None:
        async with self.database.session() as session:
            models = await MLModelRepository(session).get_scheduled()
        for model in models:
            target = self.runner.schedule_target([Step.inference(model)])
            await self.upsert(
                schedule_name(model.model_name), str(model.cron_schedule), target
            )

    async def upsert(self, name: str, cron_expression: str, target: dict) -> None:
        next_run = parse_schedule(cron_expression)
        await self.delete(name)
        self.tasks[name] = asyncio.create_task(self._fire(name, next_run, target))
        logger.info(f"Scheduled {name} with {cron_expression}")

    async def delete(self, name: str) -> None:
        task = self.tasks.pop(name, None)
        if task:
            task.cancel()
            logger.info(f"Deleted schedule {name}")

    async def close(self) -> None:
        for name in list(self.tasks):
            await self.delete(name)

    async def _fire(
        self, name: str, next_run: Callable[[datetime], datetime], target: dict
    ) -> None:
        fire_at = next_run(datetime.now(timezone.utc))
        while True:
            now = datetime.now(timezone.utc)
            await asyncio.sleep(max((fire_at - now).total_seconds(), 0))
            try:
                run_id = await self.runner.submit(target["steps"])
                logger.info(f"Schedule {name} started run {run_id}")
            except Exception:
                # A failed run must not stop the schedule, as on EventBridge
                logger.exception(f"Schedule {name} could not start a run")
            # Skip fire times missed while the process was suspended
            fire_at = next_run(max(fire_at, datetime.now(timezone.utc)))
