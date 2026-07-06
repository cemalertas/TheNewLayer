"""Tests for embedding backend resolution (no model downloads / API calls)."""

import pytest

from app.core.config import settings
from app.services.embedding import embedding_available, resolve_backend


@pytest.fixture
def patch_settings(monkeypatch):
    def apply(backend: str, openai_key: str = ""):
        monkeypatch.setattr(settings, "embedding_backend", backend)
        monkeypatch.setattr(settings, "openai_api_key", openai_key)
    return apply


class TestResolveBackend:
    def test_auto_without_openai_key_is_local(self, patch_settings):
        patch_settings("auto", openai_key="")
        assert resolve_backend() == "local"

    def test_auto_with_openai_key_is_openai(self, patch_settings):
        patch_settings("auto", openai_key="oai_x")
        assert resolve_backend() == "openai"

    def test_explicit_local(self, patch_settings):
        patch_settings("local", openai_key="oai_x")
        assert resolve_backend() == "local"

    def test_explicit_openai_without_key_is_none(self, patch_settings):
        patch_settings("openai", openai_key="")
        assert resolve_backend() is None

    def test_none_disables(self, patch_settings):
        patch_settings("none", openai_key="oai_x")
        assert resolve_backend() is None
        assert not embedding_available()

    def test_local_is_always_available(self, patch_settings):
        patch_settings("local")
        assert embedding_available()


class TestPlaceholderKeys:
    """config sanitises .env.example placeholders so they never count."""

    def test_placeholder_suffix_blanked(self):
        from app.core.config import Settings

        validate = Settings._ignore_placeholder_keys
        assert validate("sk-...") == ""
        assert validate("gsk_...") == ""
        assert validate("changeme") == ""

    def test_real_keys_kept(self):
        from app.core.config import Settings

        assert Settings._ignore_placeholder_keys("gsk_real123") == "gsk_real123"
