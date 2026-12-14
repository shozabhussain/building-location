"""Composition root for the independent HTTP service."""

import logging
from time import perf_counter
from uuid import uuid4
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, FiniteFloat
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from building_location.logging import correlation_id
from building_location.api.settings import Settings
from building_location.application.location import LocationService
from building_location.application.results import LocationResult
from building_location.domain.models import Point3D
from building_location.infrastructure.dataset import load_dataset

logger = logging.getLogger("building_location.api")


class HealthResponse(BaseModel):
    status: Literal["live", "ready"]


class LocationQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat


def get_service(request: Request) -> LocationService:
    service = request.app.state.location_service
    if service is None:
        raise HTTPException(status_code=503, detail="The location service is not ready.")
    return service


def create_app(settings: Settings | None = None) -> FastAPI | CORSMiddleware:
    settings = settings if settings is not None else Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Do not publish a partial dataset. A loading failure aborts startup.
        started = perf_counter()
        buildings = await run_in_threadpool(load_dataset, settings.dataset_path, settings.dataset_limits)
        app.state.location_service = LocationService(buildings)
        logger.info("dataset_loaded buildings=%d floors=%d elapsed_ms=%.2f",
                    len(buildings), sum(len(b.floors) for b in buildings), (perf_counter() - started) * 1000)
        try:
            yield
        finally:
            app.state.location_service = None

    app = FastAPI(title="Building Location API", version="0.1.0", lifespan=lifespan, redirect_slashes=False,
                  description="Locate one metric Cartesian point using three required finite numeric query parameters: x, y, and z.")
    app.state.location_service = None

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        # Uvicorn logs the exception; keep the response generic.
        return JSONResponse(status_code=500, content={"detail": "An internal error occurred."},
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/locations/query", response_model=LocationResult, operation_id="queryLocation",
             description="Only x, y, and z query parameters are accepted; unknown parameters return 422.",
             responses={
                 200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
                 500: {"description": "Unexpected failure; generic detail message."},
                 503: {"description": "No validated dataset is ready."},
             })
    def query_location(request: Request, params: Annotated[LocationQuery, Query()],
                       service: Annotated[LocationService, Depends(get_service)]) -> LocationResult:
        result = service.locate(Point3D(params.x, params.y, params.z))
        request.state.location_outcome = result.outcome
        return result

    @app.get("/health/live", response_model=HealthResponse)
    def live():
        return HealthResponse(status="live")

    @app.get("/health/ready", response_model=HealthResponse, responses={503: {"description": "No validated dataset is ready."}})
    def ready(service: Annotated[LocationService, Depends(get_service)]):
        return HealthResponse(status="ready")

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts), www_redirect=False)

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        if request.url.path != "/api/v1/locations/query":
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response
        request_id = uuid4().hex
        token = correlation_id.set(request_id)
        started = perf_counter()
        status = 500
        logger.info("request_start correlation_id=%s", request_id)
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            logger.info("request_complete correlation_id=%s status=%d elapsed_ms=%.2f outcome=%s",
                        request_id, status, (perf_counter() - started) * 1000,
                        getattr(request.state, "location_outcome", "-"))
            correlation_id.reset(token)

    if settings.static_dir is not None:
        # Mount last so API, health, and documentation routes take precedence.
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")
    if settings.allowed_origins:
        # Wrap the whole app so CORS also covers unexpected error responses.
        return CORSMiddleware(app, allow_origins=list(settings.allowed_origins),
                              allow_methods=["GET"], allow_headers=[])
    return app
