from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env',extra='ignore')

    postgres_user:str = Field(...)
    postgres_password:str = Field(...)
    postgres_db:str = Field(...)
    postgres_host:str = Field(default="postgres")
    postgres_port:int = Field(default=5432)

    redis_host:str = Field(...)
    redis_post:int = Field(...)
    redis_password:str = Field(...)
    #
    # celery_broker_url:str = Field(...)
    # celery_result_backend:str = Field(...)
    #
    # secret_key:str = Field(...)
    # debug:bool = Field(...)
    # allowed_hosts:str = Field(...)
    #
    # openai_api_key:str = Field(...)
    #
    # scrape_interval_hours:int = Field(...)
    # max_articles_per_source:int = Field(...)
    # playwright_headless:bool = Field(...)



    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        auth = f":{self.redis_password}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/0"