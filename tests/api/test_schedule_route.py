"""Schedule route with fake runner and scheduler, and a stub model registry."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime.app import app
from ml_platform.api.runtime.dependencies import (
    get_job_runner,
    get_model_registry,
    get_scheduler,
)
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from tests.api.fakes import FakeJobRunner, FakeScheduler

NAME = "inference-churn"


class _Registry:
    champion = True

    async def has_champion(self, model_name):
        return self.champion


@pytest.fixture()
def fakes(monkeypatch: pytest.MonkeyPatch, overrides):
    now = datetime.now(timezone.utc)
    model = MLModel(
        model_name="churn",
        feature_view="view",
        feature_refs="view:a",
        label_column="y",
        mlflow_experiment="e",
        owner="team",
        created_at=now,
        updated_at=now,
    )

    async def get_by_name(self, name):
        return model

    async def update(self, updated):
        return updated

    monkeypatch.setattr(MLModelRepository, "get_by_name", get_by_name)
    monkeypatch.setattr(MLModelRepository, "update", update)
    runner, scheduler, registry = FakeJobRunner(), FakeScheduler(), _Registry()
    overrides[get_job_runner] = lambda: runner
    overrides[get_scheduler] = lambda: scheduler
    overrides[get_model_registry] = lambda: registry
    return scheduler, registry


def _set_schedule(cron):
    return TestClient(app).post(
        "/v1/models/churn/schedule", json={"cron_schedule": cron}
    )


def test_schedule_is_created_then_removed(fakes):
    scheduler, _ = fakes

    assert _set_schedule("rate(1 day)").status_code == 200
    cron, target = scheduler.schedules[NAME]
    assert cron == "rate(1 day)"
    assert target["steps"][0]["params"]["FEATURE_REFS"] == "view:a"

    assert _set_schedule(None).status_code == 200
    assert scheduler.schedules == {}


def test_schedule_without_champion_is_400(fakes):
    scheduler, registry = fakes
    registry.champion = False

    assert _set_schedule("rate(1 day)").status_code == 400
    assert scheduler.schedules == {}
