"""Provedor oficial Google Gemini usando o SDK consolidado `google-genai`."""

from __future__ import annotations

from typing import Literal

from google import genai
from google.genai import types
from pydantic import ValidationError

from copiloto.domain.models import LLMGenerationPayload
from copiloto.providers.errors import ProviderAPIError, StructuredOutputError

_EMBED_BATCH_SIZE = 50


class GeminiProvider:
    """Implementa `EmbeddingProvider` e `LLMProvider` via `google-genai`."""

    provider_name: str = "gemini"

    def __init__(
        self,
        api_key: str,
        chat_model: str = "gemini-3.5-flash",
        embedding_model: str = "gemini-embedding-001",
        embedding_dimensions: int = 768,
    ) -> None:
        if not api_key.strip():
            raise ValueError("GEMINI_API_KEY é obrigatória para inicializar GeminiProvider.")
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.embedding_dimensions = embedding_dimensions
        self._client = genai.Client(api_key=api_key)

    def embed_texts(
        self,
        texts: list[str],
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        if not texts:
            return []

        gemini_task = "RETRIEVAL_DOCUMENT" if task_type == "document" else "RETRIEVAL_QUERY"
        vectors: list[list[float]] = []

        try:
            for start in range(0, len(texts), _EMBED_BATCH_SIZE):
                batch = texts[start : start + _EMBED_BATCH_SIZE]
                response = self._client.models.embed_content(
                    model=self.embedding_model,
                    contents=batch,
                    config=types.EmbedContentConfig(
                        task_type=gemini_task,
                        output_dimensionality=self.embedding_dimensions,
                    ),
                )
                if not response.embeddings or len(response.embeddings) != len(batch):
                    raise ProviderAPIError(
                        "Resposta inesperada do Gemini Embeddings: quantidade de vetores diverge."
                    )
                for emb in response.embeddings:
                    vectors.append(list(emb.values))
        except ProviderAPIError:
            raise
        except Exception as exc:
            raise ProviderAPIError(f"Erro ao gerar embeddings via Gemini: {exc}") from exc

        return vectors

    def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> LLMGenerationPayload:
        try:
            response = self._client.models.generate_content(
                model=self.chat_model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    response_mime_type="application/json",
                    response_json_schema=LLMGenerationPayload.model_json_schema(),
                    temperature=0.1,
                ),
            )
        except Exception as exc:
            raise ProviderAPIError(f"Erro na chamada Gemini generate_content: {exc}") from exc

        raw_text = (response.text or "").strip()
        if not raw_text:
            raise StructuredOutputError("Gemini retornou resposta vazia.")

        try:
            return LLMGenerationPayload.model_validate_json(raw_text)
        except ValidationError as exc:
            raise StructuredOutputError(f"JSON do Gemini falhou na validação de schema: {exc}") from exc
