"""
Every table of the Catalog API, in one module so tables can reference each
other without circular imports. Each table has a `*Base` with the fields its
schemas share.
"""

from typing import Optional

import sqlalchemy as sa
from sqlmodel import Field, SQLModel

from ml_platform.api.runtime.models.base import BaseMetadataModel


class MLModelBase(SQLModel):
    model_name: str = Field(description="MLflow registered model name")
    feature_view: str = Field(description="Feast feature view name")
    feature_refs: str = Field(description="Comma-separated Feast feature references")
    label_column: str = Field(description="Target column name in labels parquet")
    mlflow_experiment: str = Field(description="MLflow experiment name")
    owner: str = Field(description="Owning team or engineer")


class MLModel(BaseMetadataModel, MLModelBase, table=True):
    """One registered model in the platform catalog."""

    __tablename__ = "ml_models"
    __table_args__ = (
        # A soft-deleted model frees its name
        sa.Index(
            "ml_models_model_name_active_key",
            "model_name",
            unique=True,
            postgresql_where=sa.text("is_active"),
        ),
        {"schema": "catalog"},
    )

    cron_schedule: Optional[str] = Field(
        default=None,
        description="EventBridge Scheduler expression, null if unscheduled",
    )
