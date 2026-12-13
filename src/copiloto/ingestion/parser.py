"""Parser de Markdown com front matter YAML e filtro determinístico de vigência.

Regra de ouro (P09):
- Nunca confiar no nome do arquivo nem delegar ao LLM a exclusão de documentos antigos.
- Todo documento passa por `yaml.safe_load` e é filtrado exclusivamente por `status == "vigente"`.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import yaml

from copiloto.domain.models import DiscardedDocument, DocumentMeta, ParsedDocument

_FRONT_MATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n(.*))?\Z", re.DOTALL)


class DocumentParseError(ValueError):
    """Erro explícito quando um documento Markdown está malformado ou sem front matter válido."""


def _stringify_date(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return str(value)


def parse_markdown_document(path: Path) -> ParsedDocument:
    """Lê um documento Markdown UTF-8 e valida seu cabeçalho YAML."""
    raw_text = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER_RE.match(raw_text)
    if not match:
        raise DocumentParseError(f"Documento sem cabeçalho YAML válido: {path.name}")

    raw_yaml, body = match.group(1), (match.group(2) or "").strip()
    parsed_yaml = yaml.safe_load(raw_yaml)
    if not isinstance(parsed_yaml, dict):
        raise DocumentParseError(f"Front matter YAML não é um objeto chave-valor em: {path.name}")

    # Normaliza datas parseadas automaticamente pelo PyYAML para strings ISO consistentes
    if "vigente_desde" in parsed_yaml:
        parsed_yaml["vigente_desde"] = _stringify_date(parsed_yaml["vigente_desde"]) or ""
    if "vigente_ate" in parsed_yaml:
        parsed_yaml["vigente_ate"] = _stringify_date(parsed_yaml["vigente_ate"])
    if "versao" in parsed_yaml and parsed_yaml["versao"] is not None:
        parsed_yaml["versao"] = str(parsed_yaml["versao"])

    meta = DocumentMeta.model_validate(parsed_yaml)
    return ParsedDocument(source_file=path.name, meta=meta, body=body)


def load_knowledge_base(directory: Path) -> list[ParsedDocument]:
    """Carrega todos os arquivos `.md` de um diretório em ordem determinística."""
    if not directory.exists():
        raise FileNotFoundError(f"Diretório da base de conhecimento não encontrado: {directory}")

    md_files = sorted(directory.glob("*.md"), key=lambda p: p.name.lower())
    return [parse_markdown_document(path) for path in md_files]


def filter_vigente_documents(
    documents: list[ParsedDocument],
) -> tuple[list[ParsedDocument], list[DiscardedDocument]]:
    """Filtra documentos estritamente pelo metadado YAML `status == 'vigente'`."""
    vigentes: list[ParsedDocument] = []
    descartados: list[DiscardedDocument] = []

    for doc in documents:
        if doc.meta.is_vigente:
            vigentes.append(doc)
        else:
            descartados.append(
                DiscardedDocument(
                    id=doc.meta.id,
                    titulo=doc.meta.titulo,
                    status=doc.meta.status,
                    source_file=doc.source_file,
                    substituido_por=list(doc.meta.substituido_por),
                    motivo=f"Descartado deterministicamente por metadado YAML: status='{doc.meta.status}' (exigido 'vigente').",
                )
            )

    return vigentes, descartados
