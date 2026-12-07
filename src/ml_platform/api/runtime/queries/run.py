from ml_platform.api.runtime.queries.base import BaseQuery
from ml_platform.api.runtime.schemas.run import RunGetOutput
from ml_platform.api.runtime.services.job_runner import JobRunner


class GetRunQuery(BaseQuery):
    def __init__(self, runner: JobRunner):
        self.runner = runner

    async def _execute(self, run_id: str) -> RunGetOutput:
        return await self.runner.status(run_id)
