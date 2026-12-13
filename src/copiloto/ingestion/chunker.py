"""Estratégias de chunking para o RAG do P09: por seção `##` e por tamanho fixo (benchmark)."""

from __future__ import annotations

import re

from copiloto.domain.models import Chunk, ChunkStrategy, ParsedDocument

_SECTION_HEADING_RE = re.compile(r"^##\s+(.+)$", re.MULTILINE)


def _assert_vigente(doc: ParsedDocument) -> None:
    if not doc.meta.is_vigente:
        raise ValueError(
            f"Violação de segurança na indexação: tentativa de gerar chunks para documento "
            f"não vigente '{doc.meta.id}' (status='{doc.meta.status}')."
        )


def _build_embedding_text(doc: ParsedDocument, secao: str, content: str) -> str:
    """Enriquece o texto de embedding com contexto estrutural mantendo `content` 100% literal."""
    return (
        f"Documento: {doc.meta.id} — {doc.meta.titulo} | "
        f"Área: {doc.meta.area} | Seção: {secao}\n\n{content}"
    )


def chunk_by_section(documents: list[ParsedDocument]) -> list[Chunk]:
    """Quebra cada documento vigente em um chunk por seção `##`, preservando texto literal."""
    chunks: list[Chunk] = []

    for doc in documents:
        _assert_vigente(doc)
        parts = _SECTION_HEADING_RE.split(doc.body)
        # parts[0] = introdução antes do primeiro `##`; depois pares (título_secao, conteúdo)
        section_index = 0
        for i in range(1, len(parts), 2):
            secao = parts[i].strip()
            content = parts[i + 1].strip() if (i + 1) < len(parts) else ""
            if not content:
                continue
            section_index += 1
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.meta.id}::sec-{section_index:02d}",
                    doc_id=doc.meta.id,
                    titulo=doc.meta.titulo,
                    versao=doc.meta.versao,
                    vigente_desde=doc.meta.vigente_desde,
                    status="vigente",
                    area=doc.meta.area,
                    secao=secao,
                    strategy="section",
                    content=content,
                    embedding_text=_build_embedding_text(doc, secao, content),
                )
            )

    return chunks


def _nearest_heading(body: str, offset: int) -> str:
    """Identifica o cabeçalho `##` vigente na posição de caractere do chunk de tamanho fixo."""
    heading = "Introdução"
    for match in _SECTION_HEADING_RE.finditer(body):
        if match.start() <= offset:
            heading = match.group(1).strip()
        else:
            break
    return heading


def chunk_by_fixed_size(
    documents: list[ParsedDocument],
    chunk_size: int = 450,
    overlap: int = 90,
) -> list[Chunk]:
    """Quebra documentos vigentes em janelas fixas de caracteres com sobreposição (para benchmark)."""
    if chunk_size <= overlap:
        raise ValueError("chunk_size deve ser estritamente maior que overlap.")

    chunks: list[Chunk] = []
    step = chunk_size - overlap

    for doc in documents:
        _assert_vigente(doc)
        body = doc.body.strip()
        if not body:
            continue

        window_idx = 0
        start = 0
        while start < len(body):
            end = min(len(body), start + chunk_size)
            # Evita cortar no meio de uma palavra quando possível
            if end < len(body):
                next_space = body.rfind(" ", start + int(chunk_size * 0.7), end)
                if next_space > start:
                    end = next_space

            segment = body[start:end].strip()
            if segment:
                window_idx += 1
                secao = _nearest_heading(body, start)
                chunks.append(
                    Chunk(
                        chunk_id=f"{doc.meta.id}::fix-{window_idx:02d}",
                        doc_id=doc.meta.id,
                        titulo=doc.meta.titulo,
                        versao=doc.meta.versao,
                        vigente_desde=doc.meta.vigente_desde,
                        status="vigente",
                        area=doc.meta.area,
                        secao=secao,
                        strategy="fixed",
                        content=segment,
                        embedding_text=_build_embedding_text(doc, secao, segment),
                    )
                )

            if end >= len(body):
                break
            start += step

    return chunks


def build_chunks(
    documents: list[ParsedDocument],
    strategy: ChunkStrategy = "section",
) -> list[Chunk]:
    """Fábrica de estratégias de chunking."""
    if strategy == "section":
        return chunk_by_section(documents)
    if strategy == "fixed":
        return chunk_by_fixed_size(documents)
    raise ValueError(f"Estratégia de chunking desconhecida: {strategy}")
