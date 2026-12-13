"""Verificador determinístico de fontes e trechos literais (Código decide!).

Regras verificadas em código para CADA argumento devolvido pelo LLM:
1. A fonte `(id, secao)` TEM que estar entre os `trechos_recuperados` da consulta atual.
2. O documento citado TEM que possuir `status == "vigente"` (jamais `ARG-2024`).
3. O `trecho` citado TEM que existir literalmente no conteúdo daquela seção do documento
   (após normalização determinística apenas de marcação Markdown e espaços).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from copiloto.domain.models import Argumento, Chunk, FonteCitada
from copiloto.retrieval.hybrid_retriever import RetrievalHit

_MIN_EXCERPT_CHARS = 15


def normalize_section_key(section: str) -> str:
    """Normaliza nome de seção para comparação tolerante apenas a caixa, acento e aspas."""
    cleaned = section.replace("“", '"').replace("”", '"').replace("’", "'").strip().lower()
    norm = unicodedata.normalize("NFKD", cleaned)
    ascii_str = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_str).strip()


def normalize_excerpt_text(text: str) -> str:
    """Normaliza apenas formatação Markdown/espaçamento preservando palavras, acentos e números."""
    s = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("–", "-")
    # Remove marcações de negrito/itálico/bullet/pipes de tabela Markdown sem apagar termos
    s = re.sub(r"\*\*|__|~~|`", "", s)
    s = re.sub(r"(?m)^\s*[-*•]\s+", " ", s)
    s = re.sub(r"(?m)^\s*\d+\.\s+", " ", s)
    s = re.sub(r"\|", " ", s)
    # Remove linhas separadoras de tabela Markdown (--- ---)
    s = re.sub(r"\s*-{3,}\s*", " ", s)
    s = re.sub(r"\s+", " ", s).strip().strip("\"'").strip().lower()
    return s


@dataclass(slots=True)
class CitationRejection:
    motivo: str
    detalhe: str
    fonte_tentada: str


@dataclass(slots=True)
class CitationVerificationResult:
    valid_arguments: list[Argumento] = field(default_factory=list)
    rejections: list[CitationRejection] = field(default_factory=list)


def verify_citations(
    arguments: list[Argumento],
    retrieved_hits: list[RetrievalHit],
) -> CitationVerificationResult:
    """Audita em código se cada argumento tem fonte recuperada vigente e trecho literal real."""
    result = CitationVerificationResult()

    # Mapa exato por (doc_id_upper, normalized_section) -> lista de chunks recuperados
    by_doc_section: dict[tuple[str, str], list[Chunk]] = {}
    for hit in retrieved_hits:
        key = (hit.chunk.doc_id.strip().upper(), normalize_section_key(hit.chunk.secao))
        by_doc_section.setdefault(key, []).append(hit.chunk)

    for arg in arguments:
        doc_id_upper = arg.fonte.id.strip().upper()
        sec_key = normalize_section_key(arg.fonte.secao)
        fonte_label = f"{doc_id_upper} · {arg.fonte.secao}"

        if doc_id_upper == "ARG-2024":
            result.rejections.append(
                CitationRejection(
                    motivo="non_vigente_source",
                    detalhe="Documento substituído ARG-2024 é estritamente proibido.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        matched_chunks = by_doc_section.get((doc_id_upper, sec_key))
        if not matched_chunks:
            result.rejections.append(
                CitationRejection(
                    motivo="source_not_in_retrieved_chunks",
                    detalhe=f"Fonte '{fonte_label}' não consta nos trechos recuperados desta consulta.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        vigente_chunks = [c for c in matched_chunks if c.status == "vigente"]
        if not vigente_chunks:
            result.rejections.append(
                CitationRejection(
                    motivo="non_vigente_source",
                    detalhe=f"Fonte '{fonte_label}' não possui status='vigente'.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        norm_trecho = normalize_excerpt_text(arg.trecho)
        if len(norm_trecho) < _MIN_EXCERPT_CHARS:
            result.rejections.append(
                CitationRejection(
                    motivo="excerpt_too_short",
                    detalhe=f"Trecho citado tem menos de {_MIN_EXCERPT_CHARS} caracteres úteis.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        if "..." in arg.trecho or "…" in arg.trecho:
            result.rejections.append(
                CitationRejection(
                    motivo="excerpt_contains_ellipsis",
                    detalhe="Trecho citado contém reticências ('...'): copie um trecho contíguo literal do documento.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        # Verifica substring literal em qualquer chunk recuperado daquela (doc_id, secao)
        canonical_chunk: Chunk | None = None
        for chunk in vigente_chunks:
            norm_chunk = normalize_excerpt_text(chunk.content)
            if norm_trecho in norm_chunk:
                canonical_chunk = chunk
                break

        if canonical_chunk is None:
            result.rejections.append(
                CitationRejection(
                    motivo="excerpt_not_found_in_document",
                    detalhe=(
                        f"O trecho '{arg.trecho[:80]}' não foi encontrado literalmente na seção "
                        f"'{vigente_chunks[0].secao}' de {doc_id_upper}. Copie uma frase exata sem alterar palavras."
                    ),
                    fonte_tentada=fonte_label,
                )
            )
            continue

        # Canoniza o nome exato do documento e da seção como constam no Markdown vigente
        result.valid_arguments.append(
            Argumento(
                texto=arg.texto.strip(),
                fonte=FonteCitada(id=canonical_chunk.doc_id, secao=canonical_chunk.secao),
                trecho=arg.trecho.strip(),
            )
        )

    return result
