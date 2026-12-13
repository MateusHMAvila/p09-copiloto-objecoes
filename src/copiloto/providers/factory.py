"""Fábrica de provedores respeitando Gemini como padrão e OpenAI como fallback plugável."""

from __future__ import annotations

from copiloto.config import Settings
from copiloto.providers.gemini_provider import GeminiProvider
from copiloto.providers.openai_provider import OpenAIProvider


def build_providers(settings: Settings) -> tuple[GeminiProvider | OpenAIProvider, GeminiProvider | OpenAIProvider]:
    """Retorna `(embedding_provider, llm_provider)` conforme configuração validada."""
    chosen = settings.resolve_provider()
    if chosen == "gemini":
        provider = GeminiProvider(
            api_key=settings.gemini_api_key,
            chat_model=settings.gemini_chat_model,
            embedding_model=settings.gemini_embedding_model,
            embedding_dimensions=settings.gemini_embedding_dimensions,
        )
        return provider, provider

    provider = OpenAIProvider(
        api_key=settings.openai_api_key,
        chat_model=settings.openai_chat_model,
        embedding_model=settings.openai_embedding_model,
    )
    return provider, provider
