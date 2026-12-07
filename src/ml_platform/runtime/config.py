from pydantic_settings import BaseSettings


class BaseConfig(BaseSettings):
    """
    Base configuration class utilizing pydantic-settings.
    Validates environment variables at container startup.
    """

    aws_region: str | None = None


class JobConfig(BaseConfig):
    """
    What JobRunner gives every job it launches.
      MODEL_NAME:          the model to train or score, set by the API per run
      MLFLOW_TRACKING_URI: injected from SSM at task start
    """

    model_name: str
    mlflow_tracking_uri: str
