"""Provedor fallback plugável OpenAI usando o SDK oficial `openai`."""

from __future__ import annotations

from typing import Literal

from openai import OpenAI
from pydantic import ValidationError

from copiloto.domain.models import LLMGenerationPayload
from copiloto.providers.errors import ProviderAPIError, StructuredOutputError

_EMBED_BATCH_SIZE = 64


class OpenAIProvider:
    """Implementa `EmbeddingProvider` e `LLMProvider` via SDK oficial `openai`."""

    provider_name: str = "openai"

    def __init__(
        self,
        api_key: str,
        chat_model: str = "gpt-4o-mini",
        embedding_model: str = "text-embedding-3-small",
    ) -> None:
        if not api_key.strip():
            raise ValueError("OPENAI_API_KEY é obrigatória para inicializar OpenAIProvider.")
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self._client = OpenAI(api_key=api_key)

    def embed_texts(
        self,
        texts: list[str],
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        _ = task_type  # OpenAI text-embedding-3-small não usa task_type separado
        if not texts:
            return []

        vectors: list[list[float]] = []
        try:
            for start in range(0, len(texts), _EMBED_BATCH_SIZE):
                batch = texts[start : start + _EMBED_BATCH_SIZE]
                response = self._client.embeddings.create(
                    model=self.embedding_model,
                    input=batch,
                    encoding_format="float",
                )
                ordered = sorted(response.data, key=lambda item: item.index)
                for item in ordered:
                    vectors.append(list(item.embedding))
        except Exception as exc:
            raise ProviderAPIError(f"Erro ao gerar embeddings via OpenAI: {exc}") from exc

        return vectors

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMGenerationPayload:
        try:
            completion = self._client.chat.completions.parse(
                model=self.chat_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                response_format=LLMGenerationPayload,
                temperature=0.1,
            )
        except Exception as exc:
            raise ProviderAPIError(f"Erro na chamada OpenAI completions.parse: {exc}") from exc

        message = completion.choices[0].message
        if getattr(message, "refusal", None):
            raise StructuredOutputError(f"Modelo recusou gerar saída estruturada: {message.refusal}")

        if message.parsed is not None:
            return LLMGenerationPayload.model_validate(message.parsed.model_dump())

        raw_content = (message.content or "").strip()
        if not raw_content:
            raise StructuredOutputError("OpenAI retornou conteúdo vazio.")

        try:
            return LLMGenerationPayload.model_validate_json(raw_content)
        except ValidationError as exc:
            raise StructuredOutputError(f"JSON da OpenAI falhou na validação de schema: {exc}") from exc
