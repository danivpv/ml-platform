"""Register route: names are checked before anything is stored."""

import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime.app import app

MODEL = {
    "feature_view": "view",
    "feature_refs": "view:a",
    "label_column": "y",
    "mlflow_experiment": "e",
    "owner": "team",
}


@pytest.mark.parametrize("model_name", ["has space", "a/b", "", "x" * 55])
def test_register_with_an_invalid_name_is_422(overrides, model_name):
    response = TestClient(app).post(
        "/v1/models", json={**MODEL, "model_name": model_name}
    )

    assert response.status_code == 422
