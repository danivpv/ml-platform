"""Delete route: soft delete, MLflow tombstone, and the schedule removed."""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime.app import app
from ml_platform.api.runtime.dependencies import (
    get_model_registry,
    get_scheduler,
    get_session,
)
from ml_platform.api.runtime.exceptions import DatabaseError
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from tests.api.fakes import FailingCommitSession, FakeScheduler
from tests.api.test_rename_route import _Registry

MODEL_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
SCHEDULE = "inference-churn"
TOMBSTONE = f"churn--deleted-{MODEL_ID}"


@pytest.fixture()
def catalog(monkeypatch: pytest.MonkeyPatch, overrides):
    now = datetime.now(timezone.utc)
    model = MLModel(
        id=MODEL_ID,
        model_name="churn",
        feature_view="view",
        feature_refs="view:a",
        label_column="y",
        mlflow_experiment="e",
        owner="team",
        cron_schedule="rate(1 day)",
        created_at=now,
        updated_at=now,
    )

    async def get_by_name(self, name):
        return model if name == "churn" else None

    async def update(self, updated):
        return updated

    monkeypatch.setattr(MLModelRepository, "get_by_name", get_by_name)
    monkeypatch.setattr(MLModelRepository, "update", update)
    scheduler, registry = FakeScheduler(), _Registry()
    scheduler.schedules[SCHEDULE] = ("rate(1 day)", {})
    overrides[get_scheduler] = lambda: scheduler
    overrides[get_model_registry] = lambda: registry
    return model, scheduler, registry


def _delete(model_name):
    return TestClient(app).delete(f"/v1/models/{model_name}")


def test_delete_soft_deletes_and_tombstones_mlflow(catalog):
    model, scheduler, registry = catalog

    assert _delete("churn").status_code == 204
    assert model.is_active is False
    assert registry.names == {TOMBSTONE}
    assert scheduler.schedules == {}


def test_delete_of_a_missing_model_is_404(catalog):
    assert _delete("missing").status_code == 404


def test_failed_commit_puts_mlflow_back_and_keeps_the_schedule(catalog, overrides):
    _, scheduler, registry = catalog
    overrides[get_session] = FailingCommitSession

    assert _delete("churn").status_code == 500
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [SCHEDULE]


def test_failed_write_puts_mlflow_back_and_keeps_the_schedule(
    catalog, monkeypatch: pytest.MonkeyPatch
):
    _, scheduler, registry = catalog

    async def update(self, updated):
        raise DatabaseError(message="commit failed")

    monkeypatch.setattr(MLModelRepository, "update", update)

    assert _delete("churn").status_code == 500
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [SCHEDULE]
