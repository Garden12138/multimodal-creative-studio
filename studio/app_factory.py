from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from studio.accounts import AccountStore
from studio.api.routes import install_exception_handlers, register_routes
from studio.config import Settings
from studio.http_client import RequestsTransport
from studio.inference_client import InferenceClient
from studio.rate_limit import AttemptLimiter


def create_app(settings: Settings | None = None, transport=None) -> FastAPI:
    settings = settings or Settings.from_env()
    transport = transport or RequestsTransport()
    client = InferenceClient(settings, transport)
    accounts = AccountStore(settings.resolved_user_db_path(), ttl_seconds=settings.session_ttl_seconds)
    limiter = AttemptLimiter(settings.auth_rate_limit, settings.auth_rate_window_seconds)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield

    app = FastAPI(title="Multimodal Creative Studio", lifespan=lifespan)
    app.state.settings = settings
    app.state.client = client
    app.state.accounts = accounts
    app.state.limiter = limiter
    register_routes(app)
    install_exception_handlers(app)
    return app
