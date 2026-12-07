"""
The API's view of the MLflow model registry. Promotion and rollback belong here.
"""

import asyncio

from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from ml_platform.api.runtime.exceptions import UpstreamServiceError

# A missing model is RESOURCE_DOES_NOT_EXIST. A model without the alias is
# INVALID_PARAMETER_VALUE.
_NO_SUCH_ALIAS = {"RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"}


class ModelRegistry:
    def __init__(self, tracking_uri: str):
        self.tracking_uri = tracking_uri

    async def has_champion(self, model_name: str) -> bool:
        """Whether some version of the model carries the @champion alias."""
        client = MlflowClient(tracking_uri=self.tracking_uri)
        try:
            # MlflowClient is synchronous: keep it off the event loop
            await asyncio.to_thread(
                client.get_model_version_by_alias, model_name, "champion"
            )
        except MlflowException as e:
            if e.error_code in _NO_SUCH_ALIAS:
                return False
            raise UpstreamServiceError(
                message=f"Failed to communicate with MLflow: {e}"
            )
        return True

    async def rename(self, model_name: str, new_name: str) -> bool:
        """
        Rename the registered model. Its versions, aliases and tags follow.
        False if the model was never registered, because it was never trained.
        """
        client = MlflowClient(tracking_uri=self.tracking_uri)
        try:
            await asyncio.to_thread(
                client.rename_registered_model, model_name, new_name
            )
        except MlflowException as e:
            if e.error_code == "RESOURCE_DOES_NOT_EXIST":
                return False
            raise UpstreamServiceError(
                message=f"Failed to communicate with MLflow: {e}"
            )
        return True
