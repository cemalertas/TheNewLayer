"""/api/settings — runtime LLM provider/model switching (app-settings UI)."""

from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.config import settings as env_settings
from app.services.runtime_settings import effective, get_overrides, set_overrides

router = APIRouter(prefix="/api/settings", tags=["settings"])

PROVIDERS = ("auto", "groq", "anthropic", "openai")


class AppSettingsOut(BaseModel):
    llm_provider: str
    # which providers actually have an API key configured in .env
    providers_with_keys: dict[str, bool]
    groq_model: str
    groq_fast_model: str
    anthropic_model: str
    openai_model: str
    # env defaults, so the UI can show what "reset" returns to
    defaults: dict[str, str]


class AppSettingsIn(BaseModel):
    llm_provider: Optional[str] = Field(default=None, pattern="^(auto|groq|anthropic|openai)$")
    groq_model: Optional[str] = Field(default=None, max_length=100)
    groq_fast_model: Optional[str] = Field(default=None, max_length=100)
    anthropic_model: Optional[str] = Field(default=None, max_length=100)
    openai_model: Optional[str] = Field(default=None, max_length=100)


def _current() -> AppSettingsOut:
    return AppSettingsOut(
        llm_provider=effective("llm_provider"),
        providers_with_keys={
            "groq": bool(env_settings.groq_api_key),
            "anthropic": bool(env_settings.anthropic_api_key),
            "openai": bool(env_settings.openai_api_key),
        },
        groq_model=effective("groq_model"),
        groq_fast_model=effective("groq_fast_model"),
        anthropic_model=effective("anthropic_model"),
        openai_model=effective("openai_model"),
        defaults={
            "llm_provider": env_settings.llm_provider,
            "groq_model": env_settings.groq_model,
            "groq_fast_model": env_settings.groq_fast_model,
            "anthropic_model": env_settings.anthropic_model,
            "openai_model": env_settings.openai_model,
        },
    )


@router.get("", response_model=AppSettingsOut)
async def get_app_settings():
    get_overrides(force=True)  # fresh view for the settings panel
    return _current()


@router.put("", response_model=AppSettingsOut)
async def update_app_settings(body: AppSettingsIn):
    """Apply overrides (shared with the Celery workers via Redis).

    Sending an empty string for a field resets it to the .env default.
    API keys are not settable through the API by design."""
    set_overrides(body.model_dump(exclude_none=True))
    return _current()
