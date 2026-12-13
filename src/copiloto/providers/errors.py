"""Exceções tipadas da camada de provedores de IA."""

from __future__ import annotations


class ProviderAPIError(RuntimeError):
    """Falha de comunicação ou cota na API do provedor."""


class StructuredOutputError(ValueError):
    """Saída do LLM vazia, recusada ou inválida frente ao schema Pydantic."""
