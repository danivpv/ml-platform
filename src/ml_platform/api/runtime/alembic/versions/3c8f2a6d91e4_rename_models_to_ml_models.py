"""rename models to ml_models, unique name among active models

Revision ID: 3c8f2a6d91e4
Revises: be2d7fa00da7
Create Date: 2026-12-06 16:45:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3c8f2a6d91e4"
down_revision: Union[str, Sequence[str], None] = "be2d7fa00da7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.rename_table("models", "ml_models", schema="catalog")
    op.execute("ALTER INDEX catalog.models_pkey RENAME TO ml_models_pkey")
    op.drop_constraint(
        "models_model_name_key", "ml_models", type_="unique", schema="catalog"
    )
    op.create_index(
        "ml_models_model_name_active_key",
        "ml_models",
        ["model_name"],
        unique=True,
        schema="catalog",
        postgresql_where=sa.text("is_active"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        "ml_models_model_name_active_key", table_name="ml_models", schema="catalog"
    )
    op.create_unique_constraint(
        "models_model_name_key", "ml_models", ["model_name"], schema="catalog"
    )
    op.execute("ALTER INDEX catalog.ml_models_pkey RENAME TO models_pkey")
    op.rename_table("ml_models", "models", schema="catalog")
