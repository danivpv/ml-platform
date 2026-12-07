"""Rename route: the catalog, MLflow and the schedule move together, or not at all."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime.app import app
from ml_platform.api.runtime.dependencies import (
    get_job_runner,
    get_model_registry,
    get_scheduler,
    get_session,
)
from ml_platform.api.runtime.exceptions import DatabaseError
from ml_platform.api.runtime.models.tables import MLModel
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from tests.api.fakes import FailingCommitSession, FakeJobRunner, FakeScheduler

OLD_SCHEDULE = "inference-churn"
NEW_SCHEDULE = "inference-attrition"


class _Registry:
    """Registered model names, as MLflow would hold them."""

    def __init__(self):
        self.names = {"churn"}

    async def rename(self, model_name, new_name):
        if model_name not in self.names:
            return False
        self.names = (self.names - {model_name}) | {new_name}
        return True


@pytest.fixture()
def catalog(monkeypatch: pytest.MonkeyPatch, overrides):
    now = datetime.now(timezone.utc)
    models = {
        "churn": MLModel(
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
    }

    async def get_by_name(self, name):
        return models.get(name)

    async def update(self, updated):
        return updated

    monkeypatch.setattr(MLModelRepository, "get_by_name", get_by_name)
    monkeypatch.setattr(MLModelRepository, "update", update)
    scheduler, registry = FakeScheduler(), _Registry()
    scheduler.schedules[OLD_SCHEDULE] = ("rate(1 day)", {})
    overrides[get_job_runner] = lambda: FakeJobRunner()
    overrides[get_scheduler] = lambda: scheduler
    overrides[get_model_registry] = lambda: registry
    return models, scheduler, registry


def _rename(model_name, new_name):
    return TestClient(app).patch(
        f"/v1/models/{model_name}", json={"model_name": new_name}
    )


def test_rename_moves_mlflow_and_the_schedule(catalog):
    _, scheduler, registry = catalog

    response = _rename("churn", "attrition")

    assert response.status_code == 200
    assert response.json()["model_name"] == "attrition"
    assert registry.names == {"attrition"}
    cron, target = scheduler.schedules[NEW_SCHEDULE]
    assert cron == "rate(1 day)"
    assert target["steps"][0]["params"]["MODEL_NAME"] == "attrition"
    assert OLD_SCHEDULE not in scheduler.schedules


def test_rename_of_an_untrained_model_skips_mlflow(catalog):
    _, _, registry = catalog
    registry.names = set()

    assert _rename("churn", "attrition").status_code == 200
    assert registry.names == set()


def test_rename_to_a_taken_name_is_409(catalog):
    models, scheduler, registry = catalog
    models["attrition"] = models["churn"]

    assert _rename("churn", "attrition").status_code == 409
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [OLD_SCHEDULE]


def test_rename_of_a_missing_model_is_404(catalog):
    assert _rename("missing", "attrition").status_code == 404


def test_rename_to_the_same_name_changes_nothing(catalog):
    _, scheduler, registry = catalog

    assert _rename("churn", "churn").status_code == 200
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [OLD_SCHEDULE]


@pytest.mark.parametrize("new_name", ["has space", "a/b", "", "x" * 55])
def test_rename_to_an_invalid_name_is_422(catalog, new_name):
    _, _, registry = catalog

    assert _rename("churn", new_name).status_code == 422
    assert registry.names == {"churn"}


def test_failed_commit_puts_mlflow_and_the_schedule_back(catalog, overrides):
    _, scheduler, registry = catalog
    overrides[get_session] = FailingCommitSession

    assert _rename("churn", "attrition").status_code == 500
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [OLD_SCHEDULE]


def test_failed_write_puts_mlflow_and_the_schedule_back(
    catalog, monkeypatch: pytest.MonkeyPatch
):
    _, scheduler, registry = catalog

    async def update(self, updated):
        raise DatabaseError(message="commit failed")

    monkeypatch.setattr(MLModelRepository, "update", update)

    assert _rename("churn", "attrition").status_code == 500
    assert registry.names == {"churn"}
    assert list(scheduler.schedules) == [OLD_SCHEDULE]
