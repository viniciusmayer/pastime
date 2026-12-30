from functools import lru_cache
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_INSECURE_SECRET_KEY = "change-me-in-production-use-a-long-random-secret-key"


def _normalize_origin(url: str) -> str | None:
    raw = (url or "").strip()
    if not raw:
        return None
    parsed = urlparse(raw)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://pastime:pastime_dev_password@localhost:5432/pastime"
    secret_key: str = DEFAULT_INSECURE_SECRET_KEY
    app_base_url: str = "http://localhost:5173"
    frontend_url: str = "http://localhost:5173"
    cors_origins: str = ""
    cookie_secure: bool = False
    enable_api_docs: bool = False

    # Execução de jobs: "worker" (docker-compose com APScheduler) | "inline" (Cloud Run / serverless)
    job_execution_mode: str = "worker"
    stale_job_timeout_minutes: int = 20
    cron_tick_time_budget_seconds: int = 660
    cron_secret: str = ""
    static_dir: str = ""

    # Integração Google Cloud Scheduler & Monitoramento (opcional — ativo em produção no Cloud Run)
    gcp_project_id: str = ""
    gcp_region: str = "us-east1"
    gcp_cloud_run_url: str = ""
    gcp_daily_sync_job_name: str = "pastime-daily-sync"
    alert_email: str = "viniciusmayer@gmail.com"

    # Rate limits e cooldowns de proteção contra abuso
    ranking_recalc_cooldown_seconds: int = 15
    auth_rate_limit_per_minute: int = 30
    cron_rate_limit_per_minute: int = 10

    admin_emails: str = "viniciusmayer@gmail.com"
    dev_auth_bypass: bool = False

    google_client_id: str = ""
    google_client_secret: str = ""

    tmdb_api_key: str = ""
    mdblist_api_key: str = ""
    omdb_api_key: str = ""
    trakt_client_id: str = ""

    @property
    def admin_email_set(self) -> set[str]:
        return {
            email.strip().lower()
            for email in self.admin_emails.split(",")
            if email.strip()
        }

    @property
    def allowed_origins(self) -> list[str]:
        candidates: list[str] = [self.frontend_url, self.app_base_url]
        if self.cors_origins.strip():
            candidates.extend(self.cors_origins.split(","))
        if not self.cookie_secure:
            candidates.extend(["http://localhost:5173", "http://127.0.0.1:5173"])

        origins: list[str] = []
        for item in candidates:
            norm = _normalize_origin(item)
            if norm and norm not in origins:
                origins.append(norm)
        return origins

    @property
    def normalized_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def google_oauth_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    def validate_production_security(self) -> None:
        """Fail-fast guard: prevents starting in production with insecure defaults."""
        if not self.cookie_secure:
            return
        if self.dev_auth_bypass:
            raise RuntimeError(
                "Configuração insegura: DEV_AUTH_BYPASS=true não é permitido em produção (COOKIE_SECURE=true)."
            )
        secret = self.secret_key.strip()
        if secret == DEFAULT_INSECURE_SECRET_KEY or len(secret) < 32:
            raise RuntimeError(
                "Configuração insegura: SECRET_KEY padrão ou curta (< 32 caracteres) não é permitida em produção."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
