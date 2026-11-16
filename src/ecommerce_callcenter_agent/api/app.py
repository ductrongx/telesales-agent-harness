"""FastAPI routes and one process-scoped service lifespan."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langsmith import tracing_context

from ecommerce_callcenter_agent.api.audio import router as audio_router
from ecommerce_callcenter_agent.api.chat import router as chat_router
from ecommerce_callcenter_agent.api.errors import ErrorResponse, install_error_handlers
from ecommerce_callcenter_agent.api.improvement import router as improvement_router
from ecommerce_callcenter_agent.api.message import router as message_router
from ecommerce_callcenter_agent.api.middleware import SafetyMiddleware
from ecommerce_callcenter_agent.api.services import open_services
from ecommerce_callcenter_agent.api.settings import Settings


def create_app(settings: Settings | None = None, *, service_factory=None) -> FastAPI:
    try:
        settings = settings if settings is not None else Settings.from_env()
    except Exception:
        raise RuntimeError("Cấu hình khởi động API không hợp lệ.") from None
    factory = service_factory if service_factory is not None else open_services

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            with tracing_context(enabled=False):
                async with factory(settings) as services:
                    app.state.services = services
                    try:
                        yield
                    finally:
                        app.state.services = None
        except Exception:
            # Startup/shutdown errors must not publish credentials/provider diagnostics.
            raise RuntimeError("Không thể khởi tạo hoặc đóng dịch vụ API; kiểm tra cấu hình backend.") from None

    app = FastAPI(
        title="E-commerce Call Center Agent",
        version="0.1.0",
        description=("Existing agent runtime with optional persistent operational chat "
                     "(API_CHAT_DB). M1: one worker, no authentication. Chat history is "
                     "durable; runtime checkpoints and PII vault remain process-local. "
                     "Offline audio uses local Whisper and source-aware perception, "
                     "without executing the sales graph or writing customer memory."),
        lifespan=lifespan,
        responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    app.state.services = None
    app.state.c5_demo_running = False
    install_error_handlers(app)
    app.include_router(message_router)
    app.include_router(audio_router)
    app.include_router(chat_router)
    app.include_router(improvement_router)
    app.add_middleware(SafetyMiddleware, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type", "Last-Event-ID"],
            allow_credentials=False,
        )
    return app
