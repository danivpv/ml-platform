"""ModelRegistry: how MLflow errors are interpreted."""

import asyncio

import pytest
from mlflow.exceptions import MlflowException
from mlflow.protos.databricks_pb2 import (
    INTERNAL_ERROR,
    INVALID_PARAMETER_VALUE,
    RESOURCE_DOES_NOT_EXIST,
)

from ml_platform.api.runtime.exceptions import UpstreamServiceError
from ml_platform.api.runtime.services import model_registry
from ml_platform.api.runtime.services.model_registry import ModelRegistry


class _Client:
    error_code = None

    def __init__(self, **kwargs): ...

    def get_model_version_by_alias(self, name, alias):
        if self.error_code is not None:
            raise MlflowException("boom", error_code=self.error_code)


def _has_champion(monkeypatch, error_code):
    monkeypatch.setattr(model_registry, "MlflowClient", _Client)
    monkeypatch.setattr(_Client, "error_code", error_code)
    return asyncio.run(ModelRegistry("http://mlflow").has_champion("churn"))


def test_champion_present(monkeypatch):
    assert _has_champion(monkeypatch, None) is True


@pytest.mark.parametrize(
    "code",
    # missing model, and a model that has no such alias
    [RESOURCE_DOES_NOT_EXIST, INVALID_PARAMETER_VALUE],
)
def test_champion_absent(monkeypatch, code):
    assert _has_champion(monkeypatch, code) is False


def test_other_mlflow_errors_are_upstream_failures(monkeypatch):
    with pytest.raises(UpstreamServiceError):
        _has_champion(monkeypatch, INTERNAL_ERROR)
