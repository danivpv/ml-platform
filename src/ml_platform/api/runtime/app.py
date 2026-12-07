from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ml_platform.api.runtime.config import config
from ml_platform.api.runtime.dependencies import create_services
from ml_platform.api.runtime.exceptions import CatalogException
from ml_platform.api.runtime.routers import router
from ml_platform.runtime.logger import configure_logging

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    services = create_services(config)
    app.state.services = services
    try:
        await services.start()
        yield
    finally:
        await services.close()


app = FastAPI(title="ML Platform Catalog API", version="2.0.0", lifespan=lifespan)

app.include_router(router)


@app.exception_handler(CatalogException)
async def catalog_exception_handler(request: Request, exc: CatalogException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error_code": exc.error_id, "message": exc.message},
    )
