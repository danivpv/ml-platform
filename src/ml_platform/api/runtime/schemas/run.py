"""
Request and response bodies for job runs, named after the command or query
they serve. Each operation lists its Input, then its Output.
"""

from typing import Optional

from sqlmodel import Field, SQLModel

from ml_platform.api.runtime.models.domain import RunState

# ── GetRunQuery ────────────────────────────────────────────────────────────


class RunGetOutput(SQLModel):
    """Where a run is in its life."""

    run_id: str = Field(description="Identifier of the run")
    state: RunState = Field(description="Where the run is in its life")
    reason: Optional[str] = Field(default=None, description="Why the run ended")


# ── TriggerTrainingCommand ─────────────────────────────────────────────────


class TrainingTriggerOutput(SQLModel):
    """The training run just started."""

    run_id: str = Field(description="Identifier for tracking the run")


# ── TriggerInferenceCommand ────────────────────────────────────────────────


class InferenceTriggerOutput(SQLModel):
    """The batch inference run just started."""

    run_id: str = Field(description="Identifier for tracking the run")
