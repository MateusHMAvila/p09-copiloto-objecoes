"""Testes ponta a ponta offline do CopilotService (retry de schema, citação e abstenção)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import numpy as np

from copiloto.config import Settings
from copiloto.domain.models import Argumento, FonteCitada, LLMGenerationPayload
from copiloto.ingestion.chunker import chunk_by_section
from copiloto.ingestion.parser import filter_vigente_documents, load_knowledge_base
from copiloto.pipeline.copilot_service import CopilotService
from copiloto.providers.errors import StructuredOutputError
from copiloto.retrieval.hybrid_retriever import HybridIndexStore, tokenize_pt


class DeterministicBagEmbedder:
    """Embedder determinístico offline baseado em projeção de tokens para testes rápidos."""

    provider_name = "mock"
    embedding_model = "mock-bow-128"

    def embed_texts(
        self,
        texts: list[str],
        task_type: Literal["document", "query"] = "document",
    ) -> list[list[float]]:
        _ = task_type
        vectors: list[list[float]] = []
        for text in texts:
            vec = np.zeros(128, dtype=np.float32)
            for tok in tokenize_pt(text):
                idx = hash(tok) % 128
                vec[idx] += 1.0
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors


class ScriptedLLM:
    """LLM programável que devolve respostas ou erros definidos por tentativa."""

    provider_name = "mock"
    chat_model = "mock-llm"

    def __init__(self, responses: list[LLMGenerationPayload | Exception]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def generate_structured(self, system_prompt: str, user_prompt: str) -> LLMGenerationPayload:
        _ = system_prompt, user_prompt
        self.calls += 1
        item = self._responses.pop(0) if self._responses else RuntimeError("Sem resposta configurada")
        if isinstance(item, Exception):
            raise item
        return item


def _build_offline_store(tmp_path: Path) -> tuple[Settings, HybridIndexStore, DeterministicBagEmbedder]:
    settings = Settings(min_semantic_score=0.05, min_hybrid_score=0.001, max_llm_retries=2)
    docs = load_knowledge_base(settings.knowledge_base_dir)
    vigentes, descartados = filter_vigente_documents(docs)
    chunks = chunk_by_section(vigentes)
    embedder = DeterministicBagEmbedder()
    store = HybridIndexStore.build_and_save(
        chunks=chunks,
        discarded=descartados,
        total_files_read=len(docs),
        embedding_provider=embedder,
        index_dir=tmp_path / "index",
        strategy="section",
    )
    return settings, store, embedder


def test_invalid_schema_triggers_retry_and_recovers(tmp_path: Path) -> None:
    settings, store, embedder = _build_offline_store(tmp_path)
    valid_payload = LLMGenerationPayload(
        encontrou_na_base=True,
        justificativa_evidencia="POL-02 define parcelamento em até 10 parcelas sem juros.",
        equipe_sugerida="Financeiro",
        argumentos=[
            Argumento(
                texto="O parcelamento vigente é com entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
                fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
                trecho="entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
            ),
            Argumento(
                texto="Para pagamento à vista por Pix ou boleto, o candidato tem 5% de desconto sobre o preço do programa.",
                fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
                trecho="5% de desconto sobre o preço do programa.",
            ),
        ],
    )
    llm = ScriptedLLM([StructuredOutputError("JSON truncado"), valid_payload])
    service = CopilotService(settings, store, embedder, llm)

    resp = service.answer_objection("Posso parcelar em 18 vezes? Formas de pagamento")
    assert resp.encontrou_na_base is True
    assert resp.auditoria.tentativas_llm == 2
    assert resp.auditoria.schema_valido is True
    assert len(resp.argumentos) == 2
    assert any(r.motivo == "invalid_json_schema" for r in resp.auditoria.argumentos_rejeitados)


def test_all_unverified_citations_fallback_safely_without_silent_error(tmp_path: Path) -> None:
    settings, store, embedder = _build_offline_store(tmp_path)
    hallucinated = LLMGenerationPayload(
        encontrou_na_base=True,
        justificativa_evidencia="Inventado.",
        equipe_sugerida="Financeiro",
        argumentos=[
            Argumento(
                texto="Parcelamos em até 18 vezes sem juros no cartão.",
                fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
                trecho="Texto completamente inventado que não existe na política.",
            )
        ],
    )
    llm = ScriptedLLM([hallucinated, hallucinated, hallucinated])
    service = CopilotService(settings, store, embedder, llm)

    resp = service.answer_objection("Posso parcelar em 18 vezes? Formas de pagamento")
    assert resp.encontrou_na_base is False
    assert resp.argumentos == []
    assert "não encontrei na base" in resp.mensagem_atendente.lower()
    assert resp.auditoria.tentativas_llm == 3
    assert resp.auditoria.motivo_abstencao == "all_arguments_rejected_by_code_guardrails"


def test_retrieval_threshold_gate_abstains_without_calling_llm(tmp_path: Path) -> None:
    settings, store, embedder = _build_offline_store(tmp_path)
    settings.min_semantic_score = 0.99
    settings.min_hybrid_score = 0.99
    llm = ScriptedLLM([])
    service = CopilotService(settings, store, embedder, llm)

    resp = service.answer_objection("Vocês vendem passagem para Marte?")
    assert resp.encontrou_na_base is False
    assert resp.argumentos == []
    assert llm.calls == 0
    assert "não encontrei na base" in resp.mensagem_atendente.lower()


class RecordingLLM(ScriptedLLM):
    """ScriptedLLM que guarda os prompts recebidos, para conferir o feedback de correção."""

    def __init__(self, responses: list[LLMGenerationPayload | Exception]) -> None:
        super().__init__(responses)
        self.user_prompts: list[str] = []

    def generate_structured(self, system_prompt: str, user_prompt: str) -> LLMGenerationPayload:
        self.user_prompts.append(user_prompt)
        return super().generate_structured(system_prompt, user_prompt)


def test_verified_arguments_accumulate_across_retries_to_reach_two(tmp_path: Path) -> None:
    settings, store, embedder = _build_offline_store(tmp_path)

    def _payload(texto: str, trecho: str) -> LLMGenerationPayload:
        return LLMGenerationPayload(
            encontrou_na_base=True,
            justificativa_evidencia="POL-02 responde.",
            equipe_sugerida="Financeiro",
            argumentos=[
                Argumento(
                    texto=texto,
                    fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
                    trecho=trecho,
                )
            ],
        )

    first = _payload(
        "O parcelamento vigente é com entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
        "entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
    )
    second = _payload(
        "Pagando à vista por Pix ou boleto, o candidato tem 5% de desconto.",
        "5% de desconto sobre o preço do programa.",
    )
    llm = RecordingLLM([first, second])
    service = CopilotService(settings, store, embedder, llm)

    resp = service.answer_objection("Posso parcelar em 18 vezes? Formas de pagamento")
    assert resp.encontrou_na_base is True
    assert resp.auditoria.tentativas_llm == 2
    assert len(resp.argumentos) == 2
    # O retry diz ao modelo quantos argumentos passaram e quais fontes ele pode citar
    assert "Só 1 argumento(s)" in llm.user_prompts[1]
    assert "As ÚNICAS fontes que podem ser citadas" in llm.user_prompts[1]
    assert "POL-02 · Formas de pagamento" in llm.user_prompts[1]


def test_explicit_abstention_for_passport_at_enrollment_routes_to_admissao(tmp_path: Path) -> None:
    settings, store, embedder = _build_offline_store(tmp_path)
    abstain_payload = LLMGenerationPayload(
        encontrou_na_base=False,
        justificativa_evidencia="A base cita perda de passaporte, mas não informa se é exigido na matrícula.",
        equipe_sugerida="Preparação",
        argumentos=[],
    )
    llm = ScriptedLLM([abstain_payload])
    service = CopilotService(settings, store, embedder, llm)

    resp = service.answer_objection("Preciso já ter passaporte para me matricular?")
    assert resp.encontrou_na_base is False
    assert resp.argumentos == []
    assert resp.equipe_sugerida == "Admissão"
    assert "não encontrei na base" in resp.mensagem_atendente.lower()
