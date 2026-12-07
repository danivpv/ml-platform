from fastapi import APIRouter

from ml_platform.api.runtime.routers.v1 import ml_models, runs

router = APIRouter(prefix="/v1")
router.include_router(ml_models.router)
router.include_router(runs.router)
