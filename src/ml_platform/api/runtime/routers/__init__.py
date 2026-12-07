"""
FastAPI routes for the Catalog API. Each API version is a package with its own
prefix; routes delegate all business logic to commands and queries.
"""

from fastapi import APIRouter

from ml_platform.api.runtime.routers import health, v1

router = APIRouter()
router.include_router(health.router)
router.include_router(v1.router)
