"""LocalScheduler: EventBridge expressions, and firing from background tasks."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ml_platform.api.runtime.exceptions import InvalidScheduleError
from ml_platform.api.runtime.models.domain import JobType, Step
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from ml_platform.api.runtime.services.scheduler import LocalScheduler, parse_schedule
from tests.api.fakes import FakeJobRunner

# A Sunday
SUNDAY = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
TARGET = {"steps": [Step(JobType.INFERENCE, {"MODEL_NAME": "churn"})]}
NO_DATABASE = SimpleNamespace()


@pytest.mark.parametrize(
    "expression, after, expected",
    [
        ("rate(1 day)", SUNDAY, datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)),
        ("rate(5 minutes)", SUNDAY, datetime(2026, 12, 6, 10, 5, tzinfo=timezone.utc)),
        # Weekdays 2-6 are Monday to Friday on EventBridge
        (
            "cron(0 12 ? * 2-6 *)",
            SUNDAY,
            datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc),
        ),
        # Weekday 1 is Sunday
        (
            "cron(0 12 ? * 1 *)",
            datetime(2026, 12, 7, tzinfo=timezone.utc),
            datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc),
        ),
        # The first Monday of the month: only the weekday before `#` is renumbered
        (
            "cron(0 9 ? * 2#1 *)",
            datetime(2026, 12, 8, tzinfo=timezone.utc),
            datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc),
        ),
        (
            "cron(30 6 1 * ? *)",
            SUNDAY,
            datetime(2027, 1, 1, 6, 30, tzinfo=timezone.utc),
        ),
    ],
)
def testparse_schedule_follows_eventbridge_expressions(expression, after, expected):
    assert parse_schedule(expression)(after) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "at(2027-01-01T00:00:00)",
        "rate(1 week)",
        "cron(0 12 * * ? 2027)",
        "cron(0 12 * *)",
        "cron(99 12 * * ? *)",
        # EventBridge rejects these, so the local scheduler must too
        "rate(0 minutes)",
        "rate(1 minutes)",
        "rate(2 day)",
        "cron(0 12 * * * *)",
        "cron(0 12 ? * ? *)",
    ],
)
def test_unsupported_expressions_are_rejected(expression):
    with pytest.raises(InvalidScheduleError):
        parse_schedule(expression)


@pytest.fixture()
def instant_sleep(monkeypatch: pytest.MonkeyPatch):
    """Schedules fire on every turn of the event loop instead of waiting."""
    real_sleep = asyncio.sleep

    async def sleep(seconds):
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    return real_sleep


def test_schedule_starts_runs_until_deleted(instant_sleep):
    runner = FakeJobRunner()
    scheduler = LocalScheduler(runner, NO_DATABASE)

    async def scenario():
        await scheduler.upsert("nightly", "rate(1 day)", TARGET)
        while not runner.runs:
            await instant_sleep(0)
        task = scheduler.tasks["nightly"]
        await scheduler.delete("nightly")
        await asyncio.gather(task, return_exceptions=True)
        return task

    task = asyncio.run(scenario())

    assert list(runner.runs.values())[0] == TARGET["steps"]
    assert task.cancelled()
    assert scheduler.tasks == {}


def test_failed_run_does_not_stop_the_schedule(instant_sleep):
    scheduler = LocalScheduler(FakeJobRunner(launch_error="no capacity"), NO_DATABASE)

    async def scenario():
        await scheduler.upsert("nightly", "rate(1 day)", TARGET)
        for _ in range(5):
            await instant_sleep(0)
        alive = not scheduler.tasks["nightly"].done()
        await scheduler.close()
        return alive

    assert asyncio.run(scenario())
    assert scheduler.tasks == {}


def test_upsert_replaces_the_schedule_and_rejects_bad_expressions():
    scheduler = LocalScheduler(FakeJobRunner(), NO_DATABASE)

    async def scenario():
        await scheduler.upsert("nightly", "rate(1 day)", TARGET)
        first = scheduler.tasks["nightly"]
        await scheduler.upsert("nightly", "rate(2 days)", TARGET)
        with pytest.raises(InvalidScheduleError):
            await scheduler.upsert("nightly", "at(2027-01-01T00:00:00)", TARGET)
        await asyncio.gather(first, return_exceptions=True)
        replaced = first.cancelled() and scheduler.tasks["nightly"] is not first
        await scheduler.close()
        return replaced

    assert asyncio.run(scenario())


def test_start_reloads_the_catalog_schedules(monkeypatch: pytest.MonkeyPatch):
    model = MLModel(
        model_name="churn",
        feature_view="view",
        feature_refs="view:a",
        label_column="y",
        mlflow_experiment="e",
        owner="team",
        cron_schedule="rate(1 day)",
    )

    async def get_scheduled(self):
        return [model]

    @asynccontextmanager
    async def session():
        yield None

    monkeypatch.setattr(MLModelRepository, "get_scheduled", get_scheduled)
    scheduler = LocalScheduler(FakeJobRunner(), SimpleNamespace(session=session))

    async def scenario():
        await scheduler.start()
        names = list(scheduler.tasks)
        await scheduler.close()
        return names

    assert asyncio.run(scenario()) == ["inference-churn"]
