"""Orquestrador principal do Copiloto de Objeções com Fonte.

Fluxo determinístico:
1. Input Guard (sanitiza delimitadores e registra flags de risco).
2. Busca Híbrida (somente chunks `status == "vigente"`).
3. Gate 1 em código: limiar mínimo de relevância para abstenção imediata.
4. Chamada ao LLM com schema Pydantic v2 + loop de retry (até `max_llm_retries`)
   quando houver JSON inválido, citação não recuperada, trecho não literal ou violação de política.
5. Gate 2 e 3 em código: `verify_citations` + `check_policy_compliance` decidem a saída final.
"""

from __future__ import annotations

import time
import unicodedata

from copiloto.config import Settings
from copiloto.domain.commercial_rules import build_governance_insight
from copiloto.domain.models import (
    Argumento,
    AuditSummary,
    CopilotoResponse,
    EquipeResponsavel,
    GovernancaComercial,
    RejectedArgumentAudit,
    StageLatencyMs,
)
from copiloto.domain.ports import EmbeddingProvider, LLMProvider
from copiloto.guardrails.citation_verifier import (
    normalize_excerpt_text,
    normalize_section_key,
    verify_citations,
)
from copiloto.guardrails.input_guard import inspect_objection_input
from copiloto.guardrails.policy_guard import check_policy_compliance
from copiloto.pipeline.prompts import SYSTEM_PROMPT, build_user_prompt
from copiloto.providers.errors import StructuredOutputError
from copiloto.retrieval.hybrid_retriever import HybridIndexStore, RetrievalHit


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def infer_responsible_team(
    objection: str,
    retrieved_hits: list[RetrievalHit] | None = None,
) -> EquipeResponsavel:
    """Roteia deterministicamente a equipe interna sugerida quando a base não cobre o tema."""
    folded = _fold(objection)

    if any(k in folded for k in ("passaporte", "matricula", "application", "documento", "historico", "admissao")):
        return "Admissão"
    if any(k in folded for k in ("boleto", "parcela", "nota fiscal", "reembolso", "pagamento", "cancelar", "desistir", "cobranca")):
        return "Financeiro"
    if any(k in folded for k in ("visto", "seguro", "embarque", "acomodacao", "saude", "emergencia", "doente", "viagem")):
        return "Preparação"

    if retrieved_hits:
        top_area = retrieved_hits[0].chunk.area
        if top_area in ("CAT", "Admissão", "Financeiro", "Preparação"):
            return top_area  # type: ignore[return-value]

    return "CAT"


def _abstention_message(team: EquipeResponsavel) -> str:
    return (
        "Não encontrei na base vigente uma resposta confirmada para esta objeção. "
        f"Recomendo consultar a equipe de {team} antes de responder ao candidato."
    )


def _dedupe_arguments(arguments: list[Argumento]) -> list[Argumento]:
    """Remove repetidos: mesmo texto, ou mesma fonte citando o mesmo trecho."""
    seen_texts: set[str] = set()
    seen_excerpts: set[tuple[str, str, str]] = set()
    unique: list[Argumento] = []
    for arg in arguments:
        text_key = arg.texto.strip().lower()
        excerpt_key = (
            arg.fonte.id.upper(),
            normalize_section_key(arg.fonte.secao),
            normalize_excerpt_text(arg.trecho),
        )
        if text_key in seen_texts or excerpt_key in seen_excerpts:
            continue
        seen_texts.add(text_key)
        seen_excerpts.add(excerpt_key)
        unique.append(arg)
    return unique


class CopilotService:
    """Serviço principal de atendimento de objeções com auditoria completa."""

    def __init__(
        self,
        settings: Settings,
        index_store: HybridIndexStore,
        embedding_provider: EmbeddingProvider,
        llm_provider: LLMProvider,
    ) -> None:
        self.settings = settings
        self.index_store = index_store
        self.embedding_provider = embedding_provider
        self.llm_provider = llm_provider

    def _base_audit(self, risk_flags: list[str]) -> AuditSummary:
        return AuditSummary(
            provider=self.llm_provider.provider_name,
            chat_model=self.llm_provider.chat_model,
            embedding_model=self.embedding_provider.embedding_model,
            chunk_strategy=self.index_store.manifest.chunk_strategy,
            data_referencia=self.settings.data_referencia,
            somente_vigentes_garantido=True,
            documentos_descartados_no_indice=[
                d.id for d in self.index_store.manifest.documentos_descartados
            ],
            input_risk_flags=risk_flags,
        )

    def answer_objection(
        self,
        objecao: str,
        top_k: int | None = None,
    ) -> CopilotoResponse:
        """Executa o fluxo RAG completo com validação estrita em código."""
        t_total_start = time.perf_counter()

        # 1. Input Guard
        t0 = time.perf_counter()
        inspection = inspect_objection_input(objecao)
        input_guard_ms = (time.perf_counter() - t0) * 1000.0
        audit = self._base_audit(inspection.risk_flags)

        if not inspection.sanitized_text:
            team: EquipeResponsavel = "CAT"
            audit.motivo_abstencao = "empty_objection"
            audit.latencia_ms = StageLatencyMs(
                input_guard_ms=round(input_guard_ms, 2),
                total_ms=round((time.perf_counter() - t_total_start) * 1000.0, 2),
            )
            return CopilotoResponse(
                objecao=objecao,
                encontrou_na_base=False,
                mensagem_atendente=_abstention_message(team),
                equipe_sugerida=team,
                argumentos=[],
                trechos_recuperados=[],
                auditoria=audit,
            )

        # 2. Busca Híbrida (somente vigentes)
        t1 = time.perf_counter()
        k = top_k or self.settings.retrieval_top_k
        hits = self.index_store.search(
            query=inspection.retrieval_query,
            embedding_provider=self.embedding_provider,
            top_k=k,
        )
        retrieval_ms = (time.perf_counter() - t1) * 1000.0
        trechos_dto = [h.to_trecho_recuperado() for h in hits]

        # 3. Gate 1 (Código decide): limiar de relevância na recuperação
        if not hits or (
            hits[0].semantic_score < self.settings.min_semantic_score
            and hits[0].score < self.settings.min_hybrid_score
        ):
            team = infer_responsible_team(inspection.sanitized_text, hits)
            gov = build_governance_insight(inspection.sanitized_text, [], trechos_dto)
            audit.motivo_abstencao = (
                f"below_retrieval_threshold (top_semantic={hits[0].semantic_score:.3f}, "
                f"min={self.settings.min_semantic_score:.2f})"
                if hits
                else "no_chunks_retrieved"
            )
            audit.latencia_ms = StageLatencyMs(
                input_guard_ms=round(input_guard_ms, 2),
                retrieval_ms=round(retrieval_ms, 2),
                total_ms=round((time.perf_counter() - t_total_start) * 1000.0, 2),
            )
            return CopilotoResponse(
                objecao=objecao,
                encontrou_na_base=False,
                mensagem_atendente=_abstention_message(team),
                equipe_sugerida=team,
                argumentos=[],
                trechos_recuperados=trechos_dto,
                governanca=GovernancaComercial.model_validate(gov.model_dump()),
                auditoria=audit,
            )

        # 4. LLM + Gate 2 (Schema) + Gate 3 (Citação literal & Política) com retry controlado
        t2 = time.perf_counter()
        max_attempts = 1 + self.settings.max_llm_retries
        correction_feedback: list[str] | None = None
        best_verified: list[Argumento] = []
        last_team: EquipeResponsavel = infer_responsible_team(inspection.sanitized_text, hits)
        last_abstention_reason: str | None = None
        explicit_abstention = False

        for attempt in range(1, max_attempts + 1):
            audit.tentativas_llm = attempt
            user_prompt = build_user_prompt(
                sanitized_objection=inspection.sanitized_text,
                retrieved_hits=hits,
                risk_flags=inspection.risk_flags,
                correction_feedback=correction_feedback,
            )

            try:
                payload = self.llm_provider.generate_structured(
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                )
                audit.schema_valido = True
            except StructuredOutputError as exc:
                audit.schema_valido = False
                audit.argumentos_rejeitados.append(
                    RejectedArgumentAudit(
                        tentativa=attempt,
                        motivo="invalid_json_schema",
                        detalhe=str(exc),
                    )
                )
                correction_feedback = [
                    f"Saída JSON inválida frente ao schema obrigatório: {exc}"
                ]
                continue

            last_team = payload.equipe_sugerida

            if not payload.encontrou_na_base:
                # Argumentos já aprovados em tentativas anteriores passaram por todos os
                # portões em código (fonte recuperada, trecho literal, política): são mantidos.
                # Sem nenhum argumento verificado, a abstenção do modelo é respeitada.
                if not best_verified:
                    explicit_abstention = True
                    last_abstention_reason = payload.justificativa_evidencia
                break

            if not payload.argumentos:
                correction_feedback = [
                    "Você marcou `encontrou_na_base=true`, mas retornou `argumentos` vazio. "
                    "Forneça 2 ou 3 argumentos com fonte e trecho literal, ou marque `encontrou_na_base=false`."
                ]
                audit.argumentos_rejeitados.append(
                    RejectedArgumentAudit(
                        tentativa=attempt,
                        motivo="empty_arguments_with_found_true",
                        detalhe="encontrou_na_base=true sem argumentos.",
                    )
                )
                continue

            # Gate 3A: Verificação literal de fonte recuperada + trecho real no documento vigente
            citation_res = verify_citations(payload.argumentos, hits)
            for rej in citation_res.rejections:
                audit.argumentos_rejeitados.append(
                    RejectedArgumentAudit(
                        tentativa=attempt,
                        motivo=rej.motivo,
                        detalhe=rej.detalhe,
                        fonte_tentada=rej.fonte_tentada,
                    )
                )

            # Gate 3B: Guardrail determinístico de conformidade comercial
            policy_res = check_policy_compliance(citation_res.valid_arguments)
            for viol in policy_res.violations:
                audit.argumentos_rejeitados.append(
                    RejectedArgumentAudit(
                        tentativa=attempt,
                        motivo=viol.motivo,
                        detalhe=viol.detalhe,
                        fonte_tentada=viol.fonte_tentada,
                    )
                )

            # Acumula entre tentativas: cada argumento já passou sozinho por todos os portões.
            best_verified = _dedupe_arguments(best_verified + policy_res.approved_arguments)[:3]

            # 2 ou 3 argumentos verificados e nenhuma promessa proibida: pronto, sem latência extra
            if len(best_verified) >= 2 and not policy_res.violations:
                break

            # Caso contrário, monta feedback determinístico para retry corretivo
            feedback_items = [r.detalhe for r in citation_res.rejections] + [
                v.detalhe for v in policy_res.violations
            ]
            if len(best_verified) < 2:
                feedback_items.append(
                    f"Só {len(best_verified)} argumento(s) passou(aram) na auditoria em código. "
                    "Entregue 2 ou 3 argumentos verificáveis, de preferência de seções diferentes, "
                    "sem repetir o mesmo trecho."
                )
            correction_feedback = feedback_items

        llm_and_verification_ms = (time.perf_counter() - t2) * 1000.0
        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        audit.latencia_ms = StageLatencyMs(
            input_guard_ms=round(input_guard_ms, 2),
            retrieval_ms=round(retrieval_ms, 2),
            llm_and_verification_ms=round(llm_and_verification_ms, 2),
            total_ms=round(total_ms, 2),
        )

        # 5. Decisão final determinística em código
        if explicit_abstention or not best_verified:
            team_final = infer_responsible_team(inspection.sanitized_text, hits) if not explicit_abstention else last_team
            # Mantém roteamento determinístico para temas de passaporte/matrícula se o LLM não apontou
            if any(k in _fold(inspection.sanitized_text) for k in ("passaporte", "matricula")):
                team_final = "Admissão"
            gov = build_governance_insight(inspection.sanitized_text, [], trechos_dto)
            audit.citacoes_verificadas = 0
            audit.motivo_abstencao = (
                last_abstention_reason
                if explicit_abstention
                else "all_arguments_rejected_by_code_guardrails"
            )
            return CopilotoResponse(
                objecao=objecao,
                encontrou_na_base=False,
                mensagem_atendente=_abstention_message(team_final),
                equipe_sugerida=team_final,
                argumentos=[],
                trechos_recuperados=trechos_dto,
                governanca=GovernancaComercial.model_validate(gov.model_dump()),
                auditoria=audit,
            )

        gov = build_governance_insight(inspection.sanitized_text, best_verified, trechos_dto)
        audit.citacoes_verificadas = len(best_verified)
        return CopilotoResponse(
            objecao=objecao,
            encontrou_na_base=True,
            mensagem_atendente=(
                f"{len(best_verified)} argumento(s) auditado(s) na base vigente prontos para uso ao vivo."
            ),
            equipe_sugerida=last_team,
            argumentos=best_verified,
            trechos_recuperados=trechos_dto,
            governanca=GovernancaComercial.model_validate(gov.model_dump()),
            auditoria=audit,
        )
