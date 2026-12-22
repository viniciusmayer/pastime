from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://pastime:pastime_dev_password@localhost:5432/pastime"
    secret_key: str = "change-me-in-production-use-a-long-random-secret-key"
    app_base_url: str = "http://localhost:5173"
    frontend_url: str = "http://localhost:5173"
    cookie_secure: bool = False

    # Execução de jobs: "worker" (docker-compose com APScheduler) | "inline" (Cloud Run / serverless)
    job_execution_mode: str = "worker"
    stale_job_timeout_minutes: int = 20
    cron_secret: str = ""
    static_dir: str = ""

    admin_emails: str = "viniciusmayer@gmail.com"
    dev_auth_bypass: bool = True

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
