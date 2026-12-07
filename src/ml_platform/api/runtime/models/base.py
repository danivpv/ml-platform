import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy import event
from sqlmodel import Field as SQLField, SQLModel


class BaseMetadataModel(SQLModel):
    id: uuid.UUID = SQLField(default_factory=uuid.uuid4, primary_key=True)
    created_at: datetime = SQLField(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_type=sa.DateTime(timezone=True),  # ty: ignore[invalid-argument-type]
        nullable=False,
    )
    updated_at: datetime = SQLField(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_type=sa.DateTime(timezone=True),  # ty: ignore[invalid-argument-type]
        nullable=False,
    )
    created_by: int | None = SQLField(default=None)
    updated_by: int | None = SQLField(default=None)
    is_active: bool = SQLField(default=True)


@event.listens_for(BaseMetadataModel, "before_update", propagate=True)
def _receive_before_update(mapper, connection, target):
    target.updated_at = datetime.now(timezone.utc)
