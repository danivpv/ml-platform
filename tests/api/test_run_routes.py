"""Run routes wired to the fake runner. No database and no AWS."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime.app import app
from ml_platform.api.runtime.dependencies import get_job_runner
from ml_platform.api.runtime.models.domain import JobType, Step
from ml_platform.api.runtime.repositories.ml_model import MLModelRepository
from tests.api.fakes import FakeJobRunner


@pytest.fixture()
def runner(monkeypatch: pytest.MonkeyPatch, overrides):
    async def get_by_name(self, name):
        if name == "churn":
            return SimpleNamespace(model_name="churn", feature_refs="view:a")
        return None

    monkeypatch.setattr(MLModelRepository, "get_by_name", get_by_name)
    fake = FakeJobRunner()
    overrides[get_job_runner] = lambda: fake
    return fake


def test_predict_submits_one_step_then_reports_status(runner):
    client = TestClient(app)

    response = client.post("/v1/models/churn/predict")
    assert response.status_code == 202
    run_id = response.json()["run_id"]

    assert runner.runs[run_id] == [
        Step(JobType.INFERENCE, {"MODEL_NAME": "churn", "FEATURE_REFS": "view:a"})
    ]
    assert client.get(f"/v1/runs/{run_id}").json()["state"] == "SUCCEEDED"


def test_run_ids_may_contain_slashes(runner):
    run_id = "arn:aws:ecs:us-east-1:123456789012:task/cluster/abc"
    runner.runs[run_id] = []

    assert TestClient(app).get(f"/v1/runs/{run_id}").json()["run_id"] == run_id


def test_unknown_model_and_run_are_404(runner):
    client = TestClient(app)

    assert client.post("/v1/models/nope/train").status_code == 404
    assert client.get("/v1/runs/nope").status_code == 404


def test_launch_failure_is_reported(runner):
    runner.launch_error = "no capacity"

    response = TestClient(app).post("/v1/models/churn/train")

    assert response.status_code == 500
    assert "no capacity" in response.json()["message"]
