"""Shared fixtures: a stubbed AWS session and API dependencies without a database."""

import asyncio
from contextlib import nullcontext

import aioboto3
import pytest
from aiobotocore.stub import AioStubber

from ml_platform.api.runtime.app import app
from ml_platform.api.runtime.config import ApiConfig
from ml_platform.api.runtime.dependencies import get_session


class _StubSession:
    """Hands the code under test an already stubbed client."""

    def __init__(self, service_name, client):
        self._service_name = service_name
        self._client = client

    def client(self, service_name):
        assert service_name == self._service_name
        return nullcontext(self._client)


@pytest.fixture()
def call_aws():
    """
    Run `call(session)` against stubbed responses of one AWS service. The stubs
    validate requests against the service model, so no AWS access is needed.
    `arrange(stubber)` queues the responses.
    """

    def run(service_name, arrange, call):
        async def scenario():
            session = aioboto3.Session(
                region_name="us-east-1",
                aws_access_key_id="test",
                aws_secret_access_key="test",
            )
            async with session.client(service_name) as client:
                with AioStubber(client) as stubber:
                    arrange(stubber)
                    result = await call(_StubSession(service_name, client))
                    stubber.assert_no_pending_responses()
                    return result

        return asyncio.run(scenario())

    return run


@pytest.fixture()
def ecs_config():
    return ApiConfig(
        ecs_cluster_name="cluster",
        ecs_cluster_arn="arn:aws:ecs:us-east-1:123456789012:cluster/cluster",
        training_task_arn="train-def",
        training_sg_id="sg-train",
        training_container="training",
        inference_task_arn="arn:aws:ecs:us-east-1:123456789012:task-definition/infer:1",
        inference_sg_id="sg-infer",
        inference_container="inference",
        scheduler_role_arn="arn:aws:iam::123456789012:role/scheduler",
        private_subnets="subnet-a, subnet-b",
    )


class _Session:
    async def commit(self): ...

    async def rollback(self): ...


@pytest.fixture()
def overrides():
    """FastAPI dependency overrides, with the database session already replaced."""
    app.dependency_overrides[get_session] = _Session
    yield app.dependency_overrides
    app.dependency_overrides.clear()
