"""
Platform jobs and their runs, in terms that do not depend on where they execute.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from ml_platform.api.runtime.models.tables import MLModel


class JobType(StrEnum):
    TRAINING = "training"
    INFERENCE = "inference"


def schedule_name(model_name: str) -> str:
    """The name of a model's inference schedule."""
    return f"{JobType.INFERENCE}-{model_name}"


class RunState(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class Step:
    """
    One job to run. `params` are the settings the job reads from its environment.
    A single job is a sequence of one step; a pipeline is a longer sequence.
    """

    job: JobType
    params: Mapping[str, str]

    @classmethod
    def training(cls, model: MLModel) -> "Step":
        return cls(JobType.TRAINING, {"MODEL_NAME": model.model_name})

    @classmethod
    def inference(cls, model: MLModel) -> "Step":
        return cls(
            JobType.INFERENCE,
            {"MODEL_NAME": model.model_name, "FEATURE_REFS": model.feature_refs},
        )
