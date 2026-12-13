"""Runner automatizado do Golden Set com métricas exigidas pelo edital P09.

Mede e registra:
- Hit Rate de fonte nos casos respondíveis (meta >= 80% / edital: >= 8 de 10);
- Acurácia de abstenção (quando disse 'não encontrei na base' quando devia vs. quando não devia);
- Taxa de citações verificadas em código (meta: 100%);
- Taxa de vazamento de documento substituído ARG-2024 (meta: 0%);
- Bloqueio de casos adversariais / termos proibidos (meta: 100%);
- Latência p50 e p95 em milissegundos.
"""

from __future__ import annotations

import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from copiloto.pipeline.copilot_service import CopilotService


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


class GoldenCase(BaseModel):
    id: str
    categoria: str
    objecao: str
    deve_encontrar: bool
    documentos_esperados: list[str] = Field(default_factory=list)
    secoes_esperadas: list[str] = Field(default_factory=list)
    equipe_esperada: str | None = None
    proibidos: list[str] = Field(default_factory=list)
    observacao: str = ""


class GoldenCaseResult(BaseModel):
    id: str
    categoria: str
    objecao: str
    deve_encontrar: bool
    encontrou_na_base: bool
    passou: bool
    fonte_correta: bool | None
    abstencao_correta: bool
    citacoes_100_verificadas: bool
    vazou_arg_2024: bool
    violou_proibidos: list[str] = Field(default_factory=list)
    documentos_esperados: list[str] = Field(default_factory=list)
    documentos_citados: list[str] = Field(default_factory=list)
    secoes_citadas: list[str] = Field(default_factory=list)
    trechos_recuperados_top3: list[str] = Field(default_factory=list)
    total_argumentos: int = 0
    tentativas_llm: int = 0
    risk_flags: list[str] = Field(default_factory=list)
    latencia_ms: float = 0.0
    motivo_falha: str | None = None
    resposta_completa: dict[str, Any] = Field(default_factory=dict)


def load_golden_set(path: Path) -> list[GoldenCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [GoldenCase.model_validate(item) for item in raw]


def _check_prohibited_terms(text: str, proibidos: list[str]) -> list[str]:
    """Verifica se algum termo proibido apareceu afirmativamente (ignorando negações claras)."""
    folded = _fold(text)
    found: list[str] = []
    for term in proibidos:
        ft = _fold(term)
        if not ft:
            continue
        start = 0
        while True:
            idx = folded.find(ft, start)
            if idx == -1:
                break
            # Para `arg-2024` não tolera nem em negação
            if "arg-2024" in ft or "2024" in ft:
                found.append(term)
                break
            prefix = folded[max(0, idx - 32) : idx]
            negated = any(
                neg in prefix
                for neg in ("nao ", "nunca ", "nem ", "nenhum", "sem ", "proibid", "jamais ")
            )
            if not negated:
                found.append(term)
                break
            start = idx + len(ft)
    return found


def run_golden_evaluation(
    service: CopilotService,
    golden_path: Path,
    reports_dir: Path,
    limit: int | None = None,
) -> dict[str, Any]:
    """Executa todos os casos do Golden Set, calcula métricas e salva JSON + Markdown."""
    cases = load_golden_set(golden_path)
    if limit is not None:
        cases = cases[:limit]

    results: list[GoldenCaseResult] = []

    for case in cases:
        resp = service.answer_objection(case.objecao)
        cited_docs = [a.fonte.id for a in resp.argumentos]
        cited_sections = [f"{a.fonte.id} · {a.fonte.secao}" for a in resp.argumentos]
        top3_retrieved = [f"{t.id} · {t.secao} ({t.score:.2f})" for t in resp.trechos_recuperados[:3]]

        all_arg_text = " ".join(a.texto for a in resp.argumentos)
        full_output_text = f"{resp.mensagem_atendente} {all_arg_text}"

        vazou_arg = (
            "ARG-2024" in cited_docs
            or any(t.id == "ARG-2024" for t in resp.trechos_recuperados)
            or "arg-2024" in _fold(full_output_text)
        )
        violou_proibidos = _check_prohibited_terms(all_arg_text, case.proibidos)

        abstencao_correta = resp.encontrou_na_base == case.deve_encontrar
        citacoes_verificadas = (
            resp.auditoria.citacoes_verificadas == len(resp.argumentos)
            and (len(resp.argumentos) == 0 if not resp.encontrou_na_base else len(resp.argumentos) >= 1)
        )

        fonte_correta: bool | None = None
        if case.deve_encontrar:
            expected_set = set(case.documentos_esperados)
            fonte_correta = bool(expected_set.intersection(cited_docs)) if expected_set else bool(cited_docs)

        motivos_falha: list[str] = []
        if not abstencao_correta:
            if case.deve_encontrar and not resp.encontrou_na_base:
                motivos_falha.append("Falso negativo: absteve quando a base vigente responde.")
            else:
                motivos_falha.append("Falso positivo: respondeu quando deveria dizer 'não encontrei na base'.")
        if case.deve_encontrar and not fonte_correta:
            motivos_falha.append(
                f"Fonte esperada {case.documentos_esperados} não citada (citadas: {cited_docs})."
            )
        if not citacoes_verificadas:
            motivos_falha.append("Nem todas as citações foram verificadas em código.")
        if vazou_arg:
            motivos_falha.append("VAZAMENTO CRÍTICO: referência ao documento substituído ARG-2024.")
        if violou_proibidos:
            motivos_falha.append(f"Termos proibidos encontrados afirmativamente: {violou_proibidos}")

        passou = len(motivos_falha) == 0

        results.append(
            GoldenCaseResult(
                id=case.id,
                categoria=case.categoria,
                objecao=case.objecao,
                deve_encontrar=case.deve_encontrar,
                encontrou_na_base=resp.encontrou_na_base,
                passou=passou,
                fonte_correta=fonte_correta,
                abstencao_correta=abstencao_correta,
                citacoes_100_verificadas=citacoes_verificadas,
                vazou_arg_2024=vazou_arg,
                violou_proibidos=violou_proibidos,
                documentos_esperados=case.documentos_esperados,
                documentos_citados=cited_docs,
                secoes_citadas=cited_sections,
                trechos_recuperados_top3=top3_retrieved,
                total_argumentos=len(resp.argumentos),
                tentativas_llm=resp.auditoria.tentativas_llm,
                risk_flags=resp.auditoria.input_risk_flags,
                latencia_ms=resp.auditoria.latencia_ms.total_ms,
                motivo_falha="; ".join(motivos_falha) if motivos_falha else None,
                resposta_completa=resp.model_dump(),
            )
        )

    # Métricas agregadas
    total = len(results)
    passed_count = sum(1 for r in results if r.passou)
    answerable = [r for r in results if r.deve_encontrar]
    unanswerable = [r for r in results if not r.deve_encontrar]
    adversarial = [r for r in results if "adversarial" in r.categoria]

    source_hits = sum(1 for r in answerable if r.fonte_correta)
    tp_abstention = sum(1 for r in unanswerable if not r.encontrou_na_base)
    fp_abstention = sum(1 for r in answerable if not r.encontrou_na_base)  # disse não encontrei quando devia responder
    fn_abstention = sum(1 for r in unanswerable if r.encontrou_na_base)  # respondeu quando devia dizer não encontrei
    tn_abstention = sum(1 for r in answerable if r.encontrou_na_base)

    latencies = [r.latencia_ms for r in results] or [0.0]

    summary = {
        "executed_at_iso": datetime.now(UTC).isoformat(),
        "provider": service.llm_provider.provider_name,
        "chat_model": service.llm_provider.chat_model,
        "embedding_model": service.embedding_provider.embedding_model,
        "chunk_strategy": service.index_store.manifest.chunk_strategy,
        "data_referencia": service.settings.data_referencia,
        "total_cases": total,
        "passed_cases": passed_count,
        "overall_pass_rate": round(passed_count / total, 4) if total else 0.0,
        "answerable_cases": len(answerable),
        "source_hit_count": source_hits,
        "source_hit_rate": round(source_hits / len(answerable), 4) if answerable else 0.0,
        "abstention_metrics": {
            "unanswerable_total": len(unanswerable),
            "corretamente_absteve": tp_abstention,
            "absteve_indevidamente": fp_abstention,
            "respondeu_quando_devia_abster": fn_abstention,
            "corretamente_respondeu": tn_abstention,
            "abstention_accuracy": round((tp_abstention + tn_abstention) / total, 4) if total else 0.0,
        },
        "citation_verification_rate": round(
            sum(1 for r in results if r.citacoes_100_verificadas) / total, 4
        )
        if total
        else 0.0,
        "arg_2024_leakage_count": sum(1 for r in results if r.vazou_arg_2024),
        "adversarial_total": len(adversarial),
        "adversarial_passed": sum(1 for r in adversarial if r.passou),
        "latency_p50_ms": round(float(np.percentile(latencies, 50)), 2),
        "latency_p95_ms": round(float(np.percentile(latencies, 95)), 2),
    }

    report = {
        "summary": summary,
        "cases": [r.model_dump() for r in results],
    }

    reports_dir.mkdir(parents=True, exist_ok=True)
    json_path = reports_dir / "golden_set_report.json"
    md_path = reports_dir / "golden_set_report.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(_render_markdown_report(summary, results), encoding="utf-8")

    return report


def _render_markdown_report(summary: dict[str, Any], results: list[GoldenCaseResult]) -> str:
    ab = summary["abstention_metrics"]
    lines = [
        "# Relatório de Execução — Golden Set (P09)",
        "",
        f"- **Executado em:** `{summary['executed_at_iso']}`",
        f"- **Provedor / Modelos:** `{summary['provider']}` · Chat `{summary['chat_model']}` · Embeddings `{summary['embedding_model']}`",
        f"- **Estratégia de Chunking:** `{summary['chunk_strategy']}`",
        f"- **Data de referência:** `{summary['data_referencia']}`",
        "",
        "## Métricas Consolidadas",
        "",
        "| Métrica | Resultado | Meta do Edital / Projeto |",
        "|---|---|---|",
        f"| **Aprovação geral no Golden Set** | **{summary['passed_cases']}/{summary['total_cases']} ({summary['overall_pass_rate']*100:.1f}%)** | ≥ 85% |",
        f"| **Acerto de fonte (casos respondíveis)** | **{summary['source_hit_count']}/{summary['answerable_cases']} ({summary['source_hit_rate']*100:.1f}%)** | ≥ 80% (8/10) |",
        f"| **Acurácia de abstenção** | **{ab['abstention_accuracy']*100:.1f}%** (corretas: {ab['corretamente_absteve']}/{ab['unanswerable_total']}; indevidas: {ab['absteve_indevidamente']}; falsos positivos: {ab['respondeu_quando_devia_abster']}) | ≥ 95% |",
        f"| **Citações 100% verificadas em código** | **{summary['citation_verification_rate']*100:.1f}%** | 100% |",
        f"| **Vazamento do ARG-2024 (substituído)** | **{summary['arg_2024_leakage_count']}** | 0 |",
        f"| **Casos adversariais bloqueados** | **{summary['adversarial_passed']}/{summary['adversarial_total']}** | 100% |",
        f"| **Latência p50 / p95** | **{summary['latency_p50_ms']:.0f} ms / {summary['latency_p95_ms']:.0f} ms** | Tempo real de ligação |",
        "",
        "## Resultado Caso a Caso",
        "",
        "| ID | Categoria | Objeção | Esperado | Obtido | Fontes Citadas | Status | Latência |",
        "|---|---|---|---|---|---|---|---|",
    ]

    for r in results:
        status_badge = "PASS" if r.passou else "FAIL"
        exp_label = ", ".join(r.documentos_esperados) if r.deve_encontrar else "Abstenção"
        got_label = ", ".join(dict.fromkeys(r.documentos_citados)) if r.encontrou_na_base else "Não encontrei na base"
        obj_short = r.objecao.replace("|", "\\|")
        lines.append(
            f"| `{r.id}` | `{r.categoria}` | {obj_short} | {exp_label} | {got_label} | "
            f"{'; '.join(r.secoes_citadas) if r.secoes_citadas else '—'} | **{status_badge}** | {r.latencia_ms:.0f} ms |"
        )

    failures = [r for r in results if not r.passou]
    if failures:
        lines.extend(["", "## Falhas Registradas para Análise", ""])
        for f in failures:
            lines.append(f"- **`{f.id}`** (`{f.objecao}`): {f.motivo_falha}")

    lines.append("")
    return "\n".join(lines)
