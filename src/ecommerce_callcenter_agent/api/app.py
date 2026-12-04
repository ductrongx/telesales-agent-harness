"""FastAPI routes, the bundled operator UI, and one process-scoped service lifespan."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langsmith import tracing_context

from ecommerce_callcenter_agent.api.audio import router as audio_router
from ecommerce_callcenter_agent.api.chat import router as chat_router
from ecommerce_callcenter_agent.api.copilot import router as copilot_router
from ecommerce_callcenter_agent.api.errors import ApiError, ErrorResponse, install_error_handlers
from ecommerce_callcenter_agent.api.improvement import router as improvement_router
from ecommerce_callcenter_agent.api.message import router as message_router
from ecommerce_callcenter_agent.api.middleware import SafetyMiddleware
from ecommerce_callcenter_agent.api.policy import router as policy_router
from ecommerce_callcenter_agent.api.skills import router as skills_router
from ecommerce_callcenter_agent.api.services import open_services
from ecommerce_callcenter_agent.api.settings import Settings
from ecommerce_callcenter_agent.voice.app import router as voice_router


#: Static operator UI shipped in the repository; served from the same origin as the API so the
#: browser needs no CORS allowance and no separate static server. Business routes are registered
#: first, so these never shadow an endpoint.
UI_DIRECTORY = Path(__file__).resolve().parents[3] / "frontend"
#: SPA entry points. Deep links and page refresh must return the same document.
UI_ROUTES = ("/", "/chat", "/chat/{path:path}", "/workspace", "/workspace/{path:path}")


def mount_ui(app: FastAPI, directory: Path = UI_DIRECTORY) -> bool:
    """Serve the bundled UI from this app. No new business endpoint, no contract change."""
    index = directory / "index.html"
    assets = directory / "assets"
    if not index.is_file() or not assets.is_dir():
        return False
    app.mount("/assets", StaticFiles(directory=assets), name="ui-assets")

    async def serve_index(path: str = "") -> FileResponse:
        # A missing asset must not be answered with the HTML shell: the browser would then
        # parse a document as CSS or JavaScript and fail silently.
        if path and "." in path.rsplit("/", 1)[-1]:
            raise ApiError(404, "not_found", "Không tìm thấy tài nguyên.")
        return FileResponse(index, media_type="text/html")

    for route in UI_ROUTES:
        app.add_api_route(route, serve_index, methods=["GET"], include_in_schema=False,
                          response_class=FileResponse)
    return True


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
                        jobs = tuple(app.state.improvement_jobs.values())
                        for job in jobs:
                            job.cancel()
                        await asyncio.gather(*jobs, return_exceptions=True)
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
                     "Offline audio uses local Zipformer, speaker diarization and source-aware perception, "
                     "without executing the sales graph or writing customer memory."),
        lifespan=lifespan,
        responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    app.state.services = None
    app.state.c5_demo_running = False
    app.state.improvement_jobs = {}
    app.state.exemplar_run = None
    install_error_handlers(app)
    app.include_router(message_router)
    app.include_router(audio_router)
    app.include_router(chat_router)
    app.include_router(copilot_router)
    app.include_router(improvement_router)
    app.include_router(policy_router)
    app.include_router(skills_router)
    app.include_router(voice_router)
    app.state.ui_mounted = mount_ui(app)
    app.add_middleware(SafetyMiddleware, settings=settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type", "Last-Event-ID"],
            allow_credentials=False,
        )
    return app
