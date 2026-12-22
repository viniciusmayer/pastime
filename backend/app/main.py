from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.auth.router import router as auth_router
from app.catalog.router import router as catalog_router
from app.config import get_settings
from app.database import SessionLocal
from app.jobs.router import cron_router, router as jobs_router
from app.jobs.runner import reap_stale_job_runs
from app.ranking.router import router as ranking_router
from app.security_middleware import SecurityMiddleware
from app.seed import seed_initial_data


def _configure_logging() -> None:
    app_logger = logging.getLogger("pastime")
    app_logger.setLevel(logging.INFO)
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s [%(name)s] %(message)s"))
        app_logger.addHandler(handler)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _configure_logging()
    get_settings().validate_production_security()
    with SessionLocal() as db:
        seed_initial_data(db)
        reap_stale_job_runs(db)
    yield


def create_app(run_lifespan: bool = True) -> FastAPI:
    settings = get_settings()
    docs_enabled = settings.enable_api_docs

    app = FastAPI(
        title="pastime API",
        version="2.0.0",
        description="Plataforma multi-fonte e multi-usuário de ranking personalizado de filmes e séries.",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan if run_lifespan else None,
    )

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        same_site="lax",
        https_only=settings.cookie_secure,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Cron-Secret", "Authorization", "X-Requested-With"],
    )
    app.add_middleware(SecurityMiddleware)

    app.include_router(auth_router)
    app.include_router(ranking_router)
    app.include_router(catalog_router)
    app.include_router(jobs_router)
    app.include_router(cron_router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "2.0.0"}

    static_root = Path(settings.static_dir).resolve() if settings.static_dir else None
    if static_root and (static_root / "index.html").is_file():
        assets_dir = static_root / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        index_file = static_root / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            if not docs_enabled and full_path in ("docs", "redoc", "openapi.json"):
                raise HTTPException(status_code=404, detail="Not Found")
            if full_path:
                candidate = (static_root / full_path).resolve()
                if candidate.is_relative_to(static_root) and candidate.is_file():
                    return FileResponse(candidate)
            return FileResponse(index_file)

    return app


app = create_app()
