from __future__ import annotations

from datetime import datetime, timezone

from croniter import croniter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DataSource, User, UserRankingConfig
from app.schemas import RankingWeights


DAILY_SYNC_CRON_PRESETS: tuple[str, ...] = (
    "0 0 * * *",      # 1 vez ao dia
    "0 0 * * 0",      # 1 vez na semana
    "0 0 1,15 * *",   # A cada 15 dias
    "0 0 1 * *",      # 1 vez no mês
)


def normalize_daily_sync_cron(expr: str | None) -> str:
    """Maps any cron expression to one of the 4 canonical UTC cadence presets for daily_sync."""
    cleaned = (expr or "").strip()
    if cleaned in DAILY_SYNC_CRON_PRESETS:
        return cleaned
    parts = cleaned.split()
    if len(parts) == 5:
        _min, _hr, dom, _mon, dow = parts
        if dom == "1,15" and dow == "*":
            return "0 0 1,15 * *"
        if dom == "1" and dow == "*":
            return "0 0 1 * *"
        if dom == "*" and dow != "*":
            return "0 0 * * 0"
    return "0 0 * * *"


DEFAULT_DATA_SOURCES = [
    {
        "code": "imdb",
        "name": "IMDb (Datasets Oficiais)",
        "description": (
            "Baixa os arquivos TSV oficiais diários do IMDb (title.basics e title.ratings) "
            "para manter o catálogo canônico de filmes, séries, minisséries e documentários."
        ),
        "provides_ratings": ["imdb_rating"],
        "enabled": True,
        "cron_expression": "0 0 * * *",
        "config_json": {
            "min_votes": 5000,
            "title_types": ["movie", "tvSeries", "tvMiniSeries", "tvMovie"],
            "max_titles": 30000,
        },
    },
    {
        "code": "tmdb",
        "name": "TMDb (The Movie Database)",
        "description": (
            "Enriquece os títulos via API oficial do TMDb com pôsteres, títulos e sinopses em PT-BR, "
            "plataformas de streaming (JustWatch/BR) e nota da comunidade TMDb."
        ),
        "provides_ratings": ["tmdb_rating"],
        "enabled": True,
        "cron_expression": "0 0 * * *",
        "config_json": {
            "batch_limit": 500,
            "refresh_after_days": 30,
            "language": "pt-BR",
            "watch_region": "BR",
        },
    },
    {
        "code": "mdblist",
        "name": "MDBList (RT + Metacritic + Letterboxd + Trakt)",
        "description": (
            "Extrai em uma única chamada por título as avaliações de Rotten Tomatoes (Críticos e Audiência), "
            "Metacritic, Letterboxd e Trakt. Ideal para o plano gratuito de até 1.000 req/dia."
        ),
        "provides_ratings": ["rt_critics", "rt_audience", "metacritic", "letterboxd", "trakt_rating"],
        "enabled": True,
        "cron_expression": "0 0 * * *",
        "config_json": {
            "daily_limit": 900,
            "refresh_after_days": 30,
        },
    },
    {
        "code": "omdb",
        "name": "OMDb (Premiações + Fallback RT & Metacritic)",
        "description": (
            "Extrai premiações e indicações (Oscars, Emmys, vitórias e indicações totais) via OMDb API "
            "e complementa notas de Rotten Tomatoes (Tomatometer) e Metacritic (Metascore)."
        ),
        "provides_ratings": ["rt_critics", "metacritic"],
        "enabled": False,
        "scheduler_mode": "dedicated",
        "cron_expression": "0 * * * *",
        "config_json": {
            "daily_limit": 900,
            "refresh_after_days": 45,
        },
    },
    {
        "code": "trakt",
        "name": "Trakt (API Oficial)",
        "description": (
            "Consulta diretamente a API oficial do Trakt para notas e contagem de votos da comunidade, "
            "com forte cobertura para séries e lançamentos."
        ),
        "provides_ratings": ["trakt_rating"],
        "enabled": False,
        "cron_expression": "0 0 * * 0",
        "config_json": {
            "batch_limit": 500,
            "refresh_after_days": 30,
        },
    },
]


def compute_next_run(cron_expression: str, enabled: bool) -> datetime | None:
    if not enabled:
        return None
    try:
        base = datetime.now(timezone.utc)
        return croniter(cron_expression, base).get_next(datetime)
    except Exception:
        return None


def ensure_default_ranking_config(db: Session, user: User) -> UserRankingConfig:
    config = db.scalar(select(UserRankingConfig).where(UserRankingConfig.user_id == user.id))
    if config is None:
        config = UserRankingConfig(
            user_id=user.id,
            preset_name="balanced",
            weights_json=RankingWeights().model_dump(),
            min_votes_filter=1000,
            streaming_providers_json=[],
        )
        db.add(config)
        db.flush()
    return config


def seed_initial_data(db: Session) -> None:
    """Idempotently seeds admin user(s) (including viniciusmayer@gmail.com) and default data sources."""
    settings = get_settings()

    # 1. Seed initial admin accounts (always includes viniciusmayer@gmail.com by default)
    for admin_email in settings.admin_email_set:
        existing_user = db.scalar(select(User).where(User.email == admin_email))
        if existing_user is None:
            admin_user = User(
                email=admin_email,
                name="Vinicius Mayer" if admin_email == "viniciusmayer@gmail.com" else admin_email.split("@")[0],
                role="admin",
                is_active=True,
            )
            db.add(admin_user)
            db.flush()
            ensure_default_ranking_config(db, admin_user)
        elif existing_user.role != "admin":
            existing_user.role = "admin"
            ensure_default_ranking_config(db, existing_user)

    # 2. Seed default data sources
    for src_data in DEFAULT_DATA_SOURCES:
        existing_src = db.scalar(select(DataSource).where(DataSource.code == src_data["code"]))
        if existing_src is None:
            source = DataSource(
                code=src_data["code"],
                name=src_data["name"],
                description=src_data["description"],
                provides_ratings=src_data["provides_ratings"],
                enabled=src_data["enabled"],
                scheduler_mode=src_data.get("scheduler_mode", "daily_sync"),
                cron_expression=src_data["cron_expression"],
                config_json=src_data["config_json"],
                next_run_at=compute_next_run(src_data["cron_expression"], src_data["enabled"]),
            )
            db.add(source)

    db.commit()
