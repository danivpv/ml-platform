"""
Exceptions catalog for the API service. Its error ids are 1xxx.
"""

from ml_platform.runtime.exceptions import PlatformException


class CatalogException(PlatformException):
    """Base exception for all Catalog API errors."""

    status_code: int = 500
    error_id: str = "1000"
    message: str = "An unexpected error occurred"


class ModelNotFoundError(CatalogException):
    status_code = 404
    error_id = "1004"
    message = "Model {model_name} not found"


class ModelConflictError(CatalogException):
    status_code = 409
    error_id = "1009"
    message = "Model {model_name} already exists in the catalog."


class DatabaseError(CatalogException):
    status_code = 500
    error_id = "1010"
    message = "A database error occurred."


class RunLaunchError(CatalogException):
    status_code = 500
    error_id = "1011"
    message = "Failed to start the run."


class RunNotFoundError(CatalogException):
    status_code = 404
    error_id = "1013"
    message = "Run {run_id} not found. ECS forgets a task about an hour after it stops."


class ChampionNotFoundError(CatalogException):
    status_code = 400
    error_id = "1014"
    message = "Model {model_name} has no @champion version in MLflow. Cannot schedule inference."


class InvalidScheduleError(CatalogException):
    status_code = 400
    error_id = "1015"
    message = (
        "Schedule expression {expression} is not supported. Use rate(...) or cron(...)."
    )


class UpstreamServiceError(CatalogException):
    status_code = 502
    error_id = "1012"
    message = "Failed to communicate with an upstream service (e.g. MLflow, AWS)."
