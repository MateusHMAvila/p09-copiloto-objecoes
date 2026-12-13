"""Provedores plugáveis de LLM e Embeddings (Gemini padrão + OpenAI fallback)."""

from copiloto.providers.errors import ProviderAPIError, StructuredOutputError
from copiloto.providers.factory import build_providers

__all__ = ["build_providers", "ProviderAPIError", "StructuredOutputError"]
