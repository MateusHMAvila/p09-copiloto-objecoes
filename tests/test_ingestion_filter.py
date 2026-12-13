"""Testes de ingestão, parsing YAML e filtro determinístico `status == vigente`."""

from __future__ import annotations

from pathlib import Path

import pytest

from copiloto.config import Settings
from copiloto.ingestion.chunker import build_chunks, chunk_by_fixed_size, chunk_by_section
from copiloto.ingestion.parser import (
    DocumentParseError,
    filter_vigente_documents,
    load_knowledge_base,
    parse_markdown_document,
)


def test_official_knowledge_base_filters_arg_2024_deterministically() -> None:
    settings = Settings()
    docs = load_knowledge_base(settings.knowledge_base_dir)
    assert len(docs) == 10

    vigentes, descartados = filter_vigente_documents(docs)
    vigente_ids = {d.meta.id for d in vigentes}
    descartado_ids = {d.id for d in descartados}

    assert len(vigentes) == 9
    assert len(descartados) == 1
    assert "ARG-2024" in descartado_ids
    assert "ARG-2024" not in vigente_ids
    assert all(d.meta.status == "vigente" for d in vigentes)


def test_filter_uses_yaml_metadata_and_never_relies_on_filename(tmp_path: Path) -> None:
    # Arquivo com nome "oficial-vigente" mas YAML status: substituido -> DEVE ser descartado
    fake_old = tmp_path / "00-politica-oficial-vigente.md"
    fake_old.write_text(
        "---\nid: OLD-99\ntitulo: Regra Antiga Disfarçada\nstatus: substituido\narea: CAT\n---\n\n## Sec\nTexto antigo.",
        encoding="utf-8",
    )
    # Arquivo com nome "SUBSTITUIDO" mas YAML status: vigente -> DEVE entrar
    fake_new = tmp_path / "99-biblioteca-SUBSTITUIDO.md"
    fake_new.write_text(
        "---\nid: POL-99\ntitulo: Regra Nova\nstatus: vigente\narea: CAT\n---\n\n## Sec\nTexto vigente.",
        encoding="utf-8",
    )

    docs = load_knowledge_base(tmp_path)
    vigentes, descartados = filter_vigente_documents(docs)

    assert [d.meta.id for d in vigentes] == ["POL-99"]
    assert [d.id for d in descartados] == ["OLD-99"]


def test_parse_raises_explicit_error_without_front_matter(tmp_path: Path) -> None:
    broken = tmp_path / "sem_yaml.md"
    broken.write_text("# Apenas markdown sem front matter\n\nTexto.", encoding="utf-8")

    with pytest.raises(DocumentParseError):
        parse_markdown_document(broken)


def test_section_and_fixed_chunkers_cover_all_vigente_docs_and_reject_non_vigente() -> None:
    settings = Settings()
    docs = load_knowledge_base(settings.knowledge_base_dir)
    vigentes, _ = filter_vigente_documents(docs)

    sec_chunks = chunk_by_section(vigentes)
    fix_chunks = chunk_by_fixed_size(vigentes, chunk_size=450, overlap=90)

    assert len(sec_chunks) >= 35
    assert len(fix_chunks) >= 20
    assert {c.doc_id for c in sec_chunks} == {d.meta.id for d in vigentes}
    assert all(c.status == "vigente" for c in sec_chunks)
    assert all(c.doc_id != "ARG-2024" for c in sec_chunks)
    assert all(c.status == "vigente" for c in fix_chunks)

    # Tentar passar documento não vigente para o chunker deve falhar explicitamente
    with pytest.raises(ValueError, match="não vigente"):
        build_chunks(docs, strategy="section")
