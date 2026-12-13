"""Testes unitários para o adaptador oficial do Gemini (`GeminiProvider`)."""

from __future__ import annotations

from types import SimpleNamespace

from copiloto.domain.models import LLMGenerationPayload
from copiloto.providers.gemini_provider import GeminiProvider


def test_gemini_provider_usa_response_json_schema_sem_response_schema(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class FakeModels:
        def generate_content(self, *, model: str, contents: str, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return SimpleNamespace(
                text=(
                    '{"encontrou_na_base": false, '
                    '"justificativa_evidencia": "Sem evidência suficiente.", '
                    '"equipe_sugerida": "CAT", '
                    '"argumentos": []}'
                )
            )

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.models = FakeModels()

    monkeypatch.setattr("copiloto.providers.gemini_provider.genai.Client", FakeClient)

    provider = GeminiProvider(api_key="chave-ficticia-para-teste")
    payload = provider.generate_structured(
        system_prompt="Sistema",
        user_prompt="Pergunta",
    )

    assert isinstance(payload, LLMGenerationPayload)
    assert payload.encontrou_na_base is False
    config = captured["config"]
    assert getattr(config, "response_schema", None) is None
    assert getattr(config, "response_json_schema", None) == LLMGenerationPayload.model_json_schema()
