from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker

from app.engine import build_runner
from app.services.inbox import InboxService
from app.api import agent as agent_api
from app.api import health as health_api
from app.api import inbox as inbox_api
from app.api import orders as orders_api
from app.api.errors import error_response, install_error_handlers
from app.config import Settings, get_settings
from app.database import init_db, make_engine, make_session_factory
from app.logging import configure_logging, correlation_id_var
from app.tracing import configure_tracing

log = logging.getLogger("app")


def create_app(
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    chat_model_factory: Callable | None = None,
    runner: Any | None = None,
    recovery_model_factory: Callable | None = None,
) -> FastAPI:
    """App factory. Tests inject a temp DB, a fake chat model factory and/or a runner."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        if settings.agent_engine == "langgraph":  # LangSmith belongs to the LangGraph engine only
            configure_tracing(settings)
        if session_factory is None:
            engine = make_engine(settings.database_path)
            init_db(engine)
            app.state.session_factory = make_session_factory(engine)
        if runner is None:
            app.state.runner = build_runner(settings, app.state.session_factory, chat_model_factory)
        app.state.inbox = InboxService(app.state.session_factory, app.state.runner, settings)
        yield
        app.state.inbox.close()
        if runner is None:
            app.state.runner.close()

    app = FastAPI(title="AI Order Agent", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.recovery_model_factory = recovery_model_factory  # tests inject a scripted draft model
    if session_factory is not None:
        app.state.session_factory = session_factory
    if runner is not None:
        app.state.runner = runner

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=["X-Correlation-ID"],
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        cid = request.headers.get("X-Correlation-ID") or uuid.uuid4().hex
        token = correlation_id_var.set(cid)
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error", extra={"path": request.url.path})
            response = error_response(500, "INTERNAL_ERROR", "Internal server error")
        finally:
            correlation_id_var.reset(token)
        response.headers["X-Correlation-ID"] = cid
        return response

    install_error_handlers(app)
    app.include_router(health_api.router)
    app.include_router(agent_api.router)
    app.include_router(orders_api.router)
    app.include_router(inbox_api.router)
    return app


app = create_app()
