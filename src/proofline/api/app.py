"""Explicit application factory. Importing this module reads no environment or database."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware

from proofline.api.errors import register_error_handlers
from proofline.api.middleware import register_request_middleware
from proofline.api.routes import register_routes
from proofline.api.static import register_static_ui
from proofline.application.guests import GuestSessions
from proofline.application.service import WorkflowService
from proofline.config import Settings
from proofline.persistence.database import Database, open_database
from proofline.providers.live import LiveProvider
from proofline.providers.replay import ReplayCatalog, ReplayProvider


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    provider: ReplayProvider | None = None,
    live_provider: LiveProvider | None = None,
) -> FastAPI:
    config = settings if settings is not None else Settings()
    owns_database = database is None
    active_database = database if database is not None else open_database(config.database_url)
    active_provider = provider if provider is not None else ReplayCatalog(config.fixtures_dir)
    service = WorkflowService(active_database, config, active_provider, live_provider=live_provider)

    def prepare_inbox() -> bool:
        if not service.is_ready():
            return False
        if (
            not config.auto_prepare_replay
            or config.guest_mode
            or not isinstance(active_provider, ReplayCatalog)
        ):
            return True
        try:
            return service.runs.prepare_initial(
                tuple(seed.input.case_id for seed in active_provider.cases)
            )
        except SQLAlchemyError:
            logging.getLogger(__name__).warning("Storage unavailable during initial preparation")
            return False

    async def await_seed(stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                if await run_in_threadpool(prepare_inbox):
                    return

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        pending = None
        try:
            complete = await run_in_threadpool(prepare_inbox)
            if not complete and config.auto_prepare_replay and not config.guest_mode:
                pending = asyncio.create_task(await_seed(stop))
            yield
        finally:
            stop.set()
            if pending is not None:
                await pending
            await run_in_threadpool(service.runs.shutdown)
            if owns_database:
                await run_in_threadpool(active_database.dispose)

    app = FastAPI(title="Proofline API", version="0.4.0", lifespan=lifespan)
    app.state.service = service
    app.state.guest_sessions = None
    if config.guest_mode:
        catalog = (
            active_provider
            if isinstance(active_provider, ReplayCatalog)
            else ReplayCatalog(config.fixtures_dir)
        )
        app.state.guest_sessions = GuestSessions(active_database, catalog)
    register_error_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.app_origin, *config.dev_origins],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Request-ID", "Prefer"],
        expose_headers=["X-Request-ID", "Location", "Preference-Applied"],
    )
    register_request_middleware(app, config)
    register_routes(app, service)
    register_static_ui(app, config.ui_dir)
    return app
