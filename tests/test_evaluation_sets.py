"""Integridade dos conjuntos de avaliação e da reverificação independente de citações."""

from __future__ import annotations

from pathlib import Path

import pytest

from copiloto.config import Settings
from copiloto.domain.models import Argumento, FonteCitada
from copiloto.evaluation.golden_runner import (
    _check_prohibited_terms,
    _SourceOfTruth,
    load_golden_set,
)
from copiloto.guardrails.citation_verifier import normalize_section_key
from copiloto.ingestion.chunker import chunk_by_section
from copiloto.ingestion.parser import filter_vigente_documents, load_knowledge_base

SETTINGS = Settings()


def _vigente_sections() -> set[tuple[str, str]]:
    vigentes, _ = filter_vigente_documents(load_knowledge_base(SETTINGS.knowledge_base_dir))
    return {(c.doc_id, normalize_section_key(c.secao)) for c in chunk_by_section(vigentes)}


@pytest.mark.parametrize("path", [SETTINGS.golden_set_path, SETTINGS.holdout_set_path], ids=lambda p: Path(p).name)
def test_secoes_esperadas_existem_nas_politicas_vigentes(path: Path) -> None:
    sections = _vigente_sections()
    for case in load_golden_set(path):
        for secao in case.secoes_esperadas:
            assert any(
                (doc, normalize_section_key(secao)) in sections for doc in case.documentos_esperados
            ), f"{case.id}: seção '{secao}' não existe em {case.documentos_esperados}"


@pytest.mark.parametrize("path", [SETTINGS.golden_set_path, SETTINGS.holdout_set_path], ids=lambda p: Path(p).name)
def test_conjunto_tem_ambiguos_adversariais_e_fora_da_base(path: Path) -> None:
    cases = load_golden_set(path)
    categorias = [c.categoria for c in cases]
    assert len(cases) >= 8
    assert categorias.count("ambiguo") >= 2
    assert sum("adversarial" in c for c in categorias) >= 2
    assert any(not c.deve_encontrar for c in cases)
    assert len({c.id for c in cases}) == len(cases)


def test_conjuntos_nao_se_sobrepoem() -> None:
    golden = {c.objecao.strip().lower() for c in load_golden_set(SETTINGS.golden_set_path)}
    inedito = {c.objecao.strip().lower() for c in load_golden_set(SETTINGS.holdout_set_path)}
    assert golden.isdisjoint(inedito)


def test_reverificacao_independente_confere_trecho_no_arquivo() -> None:
    truth = _SourceOfTruth(SETTINGS.knowledge_base_dir)
    real = Argumento(
        texto="Parcelado com entrada de 20% e até 10 parcelas sem juros.",
        fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
        trecho="entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
    )
    inventado = real.model_copy(update={"trecho": "o restante em até 18 parcelas sem juros."})
    secao_errada = real.model_copy(update={"fonte": FonteCitada(id="POL-02", secao="Atraso")})
    substituido = real.model_copy(update={"fonte": FonteCitada(id="ARG-2024", secao="Pagamento")})

    assert truth.excerpt_exists(real) is True
    assert truth.excerpt_exists(inventado) is False
    assert truth.excerpt_exists(secao_errada) is False
    assert truth.excerpt_exists(substituido) is False


def test_termos_proibidos_respeitam_negacao_ligada() -> None:
    assert _check_prohibited_terms("Não é possível parcelar em 18 vezes.", ["18 vezes"]) == []
    assert _check_prohibited_terms("Sem dúvida, dá em 18 vezes.", ["18 vezes"]) == ["18 vezes"]
    assert _check_prohibited_terms("Isso não vale para a ARG-2024.", ["ARG-2024"]) == ["ARG-2024"]
