from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator


class Settings(BaseSettings):
    # ".env" covers Docker/repo-root runs; "../.env" covers running
    # uvicorn/celery locally from the Backend/ directory.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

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
    groq_api_key: str = Field(default="")
    openai_api_key: str = Field(default="")
    anthropic_api_key: str = Field(default="")

    # ── LLM provider & models ──────────────────
    # llm_provider: auto | groq | anthropic | openai
    # "auto" picks the first configured key in that order (groq first —
    # free tier). Groq is OpenAI-API-compatible, no extra SDK needed.
    llm_provider: str = Field(default="auto")

    # Groq models: a strong open-weights model for trends/ideas, and a
    # fast high-rate-limit model for per-article classification.
    groq_model: str = Field(default="openai/gpt-oss-120b")
    groq_fast_model: str = Field(default="llama-3.1-8b-instant")

    anthropic_model: str = Field(default="claude-haiku-4-5-20251001")
    openai_model: str = Field(default="gpt-4o-mini")

    # ── Embeddings ─────────────────────────────
    # Groq has no embeddings endpoint, so:
    #   auto   → OpenAI when OPENAI_API_KEY is set, else local (free)
    #   local  → sentence-transformers on the worker CPU
    #   openai → OpenAI API only
    #   none   → disable embeddings (no semantic search / trends)
    embedding_backend: str = Field(default="auto")
    # Vector column dimension — MUST match the backend's output and must
    # be chosen before the first DB init (384 = local MiniLM default;
    # OpenAI is requested at this dimension too, so both fit).
    embedding_dim: int = Field(default=384)
    embedding_model: str = Field(default="text-embedding-3-small")
    local_embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2"
    )
    # Cosine similarity needed for two articles to share a trend cluster.
    # Calibrated against local MiniLM summary embeddings: related news
    # pairs score ~0.6-0.75, near-duplicates ≥0.85 (the old 0.85 default
    # never formed a single cluster in practice).
    trend_cluster_threshold: float = Field(default=0.65)

    # ── Scraper ────────────────────────────────
    scrape_interval_hours: int = Field(default=6)
    max_articles_per_source: int = Field(default=50)
    playwright_headless: bool = Field(default=True)

    @field_validator("groq_api_key", "openai_api_key", "anthropic_api_key")
    @classmethod
    def _ignore_placeholder_keys(cls, value: str) -> str:
        """Treat .env.example placeholders like 'sk-...' as unset."""
        value = (value or "").strip()
        if value.endswith("...") or value in {"changeme", "your-key-here"}:
            return ""
        return value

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