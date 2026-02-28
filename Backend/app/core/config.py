from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Database ───────────────────────────────
    postgres_user: str = Field(...)
    postgres_password: str = Field(...)
    postgres_db: str = Field(...)
    postgres_host: str = Field(default="postgres")
    postgres_port: int = Field(default=5432)

    # ── Redis ──────────────────────────────────
    redis_host: str = Field(default="redis")
    redis_port: int = Field(default=6379)
    redis_password: str = Field(default="")

    # ── Celery ─────────────────────────────────
    celery_broker_url: str = Field(default="")
    celery_result_backend: str = Field(default="")

    # ── FastAPI ────────────────────────────────
    secret_key: str = Field(default="changeme")
    debug: bool = Field(default=True)
    allowed_hosts: str = Field(default="localhost,127.0.0.1")

    # ── AI Keys ────────────────────────────────
    openai_api_key: str = Field(default="")
    anthropic_api_key: str = Field(default="")

    # ── Scraper ────────────────────────────────
    scrape_interval_hours: int = Field(default=6)
    max_articles_per_source: int = Field(default=50)
    playwright_headless: bool = Field(default=True)

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        """Needed by Alembic (which doesn't support async drivers)."""
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/0"  # FIXED: was redis_post


settings = Settings()