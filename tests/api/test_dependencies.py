"""Service construction from configuration, and the app lifespan."""

import docker
import pytest
from fastapi.testclient import TestClient

from ml_platform.api.runtime import app as app_module
from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.dependencies import Services, create_services
from ml_platform.api.runtime.services.database import Database
from ml_platform.api.runtime.services.job_runner import EcsJobRunner, LocalJobRunner
from ml_platform.api.runtime.services.scheduler import (
    EventBridgeScheduler,
    LocalScheduler,
)


@pytest.fixture()
def no_docker(monkeypatch: pytest.MonkeyPatch):
    """LocalJobRunner connects to Docker when built; tests hand it nothing."""
    monkeypatch.setattr(docker, "from_env", lambda: None)


def test_local_backend_builds_docker_services(no_docker):
    services = create_services(ApiConfig(job_backend="local"))

    assert isinstance(services.job_runner, LocalJobRunner)
    assert isinstance(services.scheduler, LocalScheduler)
    assert services.scheduler.runner is services.job_runner


def test_aws_backend_builds_aws_services():
    services = create_services(ApiConfig(job_backend="aws"))

    assert isinstance(services.job_runner, EcsJobRunner)
    assert isinstance(services.scheduler, EventBridgeScheduler)


def test_lifespan_builds_services_at_startup_and_closes_them(
    monkeypatch: pytest.MonkeyPatch,
):
    closed = []

    async def close(self):
        closed.append(self)

    monkeypatch.setattr(app_module, "config", ApiConfig(job_backend="aws"))
    monkeypatch.setattr(Database, "close", close)

    with TestClient(app_module.app) as client:
        assert isinstance(app_module.app.state.services, Services)
        assert client.get("/health").status_code == 200
        assert closed == []

    assert closed == [app_module.app.state.services.database]


def test_lifespan_starts_the_scheduler(monkeypatch: pytest.MonkeyPatch, no_docker):
    started = []

    async def start(self):
        started.append(self)

    monkeypatch.setattr(app_module, "config", ApiConfig(job_backend="local"))
    monkeypatch.setattr(LocalScheduler, "start", start)

    with TestClient(app_module.app):
        assert started == [app_module.app.state.services.scheduler]
