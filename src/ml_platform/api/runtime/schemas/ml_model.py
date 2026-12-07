"""
Request and response bodies for registered models, named after the command or
query they serve. Each operation lists its Input, then its Output.
"""

import uuid
from datetime import datetime
from typing import List, Optional

from sqlmodel import Field, SQLModel

from ml_platform.api.runtime.models.tables import MLModelBase

# A model name is also an EventBridge schedule name (`inference-<name>`, at most
# 64 characters of these) and a URL path segment
MODEL_NAME_PATTERN = r"^[0-9A-Za-z_.-]+$"
MODEL_NAME_MAX_LENGTH = 54

# ── GetMLModelQuery ────────────────────────────────────────────────────────


class MLModelGetOutput(MLModelBase):
    """A registered model, as stored in the catalog."""

    id: uuid.UUID
    cron_schedule: Optional[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    created_by: Optional[int]
    updated_by: Optional[int]


# ── ListMLModelsQuery ──────────────────────────────────────────────────────

MLModelListOutput = List[MLModelGetOutput]


# ── CreateMLModelCommand ───────────────────────────────────────────────────


class MLModelCreateInput(MLModelBase):
    """Payload for registering a new model in the catalog."""

    model_name: str = Field(
        description="MLflow registered model name",
        min_length=1,
        max_length=MODEL_NAME_MAX_LENGTH,
        schema_extra={"pattern": MODEL_NAME_PATTERN},
    )


class MLModelCreateOutput(MLModelGetOutput):
    """A registered model, after creation."""


# ── RenameMLModelCommand ───────────────────────────────────────────────────


class MLModelRenameInput(SQLModel):
    """Payload for renaming a model, in the catalog and in MLflow."""

    model_name: str = Field(
        description="New MLflow registered model name",
        min_length=1,
        max_length=MODEL_NAME_MAX_LENGTH,
        schema_extra={"pattern": MODEL_NAME_PATTERN},
    )


class MLModelRenameOutput(MLModelGetOutput):
    """A registered model, after its rename."""


# ── UpdateMLModelScheduleCommand ───────────────────────────────────────────


class MLModelUpdateScheduleInput(SQLModel):
    """Payload for updating a model's batch inference schedule."""

    cron_schedule: Optional[str] = Field(
        description="EventBridge Scheduler expression, null to unschedule",
        schema_extra={"examples": ["rate(1 day)", "cron(0 12 * * ? *)"]},
    )


class MLModelUpdateScheduleOutput(MLModelGetOutput):
    """A registered model, after its schedule changed."""
