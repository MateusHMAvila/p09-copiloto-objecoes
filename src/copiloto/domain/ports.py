"""Portas (Protocols) da Clean Architecture para desacoplar provedores de IA."""

from __future__ import annotations

from typing import Literal, Protocol

from copiloto.domain.models import LLMGenerationPayload


class EmbeddingProvider(Protocol):
    """Interface plugável para geração de embeddings (Gemini ou OpenAI)."""

    provider_name: str
    embedding_model: str

    def embed_texts(
        self,
        texts: list[str],
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]: ...


class LLMProvider(Protocol):
    """Interface plugável para geração com saída estruturada validada."""

    provider_name: str
    chat_model: str

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMGenerationPayload: ...
