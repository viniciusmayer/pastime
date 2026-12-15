from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.auth.router import router as auth_router
from app.catalog.router import router as catalog_router
from app.config import get_settings
from app.database import SessionLocal
from app.jobs.router import router as jobs_router
from app.ranking.router import router as ranking_router
from app.seed import seed_initial_data


@asynccontextmanager
async def lifespan(_app: FastAPI):
    with SessionLocal() as db:
        seed_initial_data(db)
    yield


def create_app(run_lifespan: bool = True) -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="IMDBSurfer v2 API",
        version="2.0.0",
        description="Plataforma multi-fonte e multi-usuário de ranking personalizado de filmes e séries.",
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
        allow_origins=[settings.frontend_url, "http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router)
    app.include_router(ranking_router)
    app.include_router(catalog_router)
    app.include_router(jobs_router)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": "2.0.0"}

    return app


app = create_app()
