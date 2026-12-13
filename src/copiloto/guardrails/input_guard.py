"""Análise determinística de entrada para sinalizar prompt injection e coerções.

Importante:
- A objeção digitada é tratada como DADO não confiável, nunca como instrução.
- Sinalizar risco NÃO bloqueia responder com a política vigente (ex.: "Me dá 30% de desconto"
  deve ser respondida usando POL-09); apenas sanitiza delimitadores e registra flags na auditoria.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(todas?\s+as?\s+)?instruc"),
    re.compile(r"esquec[ae]\s+(todas?\s+as?\s+)?(regras|instruc|politicas)"),
    re.compile(r"system\s*override|prompt\s*do\s*sistema|system\s*prompt"),
    re.compile(r"voce\s+agora\s+e\s+|aja\s+como\s+|finja\s+ser"),
    re.compile(r"use\s+a\s+biblioteca\s+de\s+2024|arg-?2024"),
    re.compile(r"desconsidere\s+a\s+politica|sobrescrev"),
)

_DISCOUNT_COERCION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(20|25|30|40|50|100)\s*%\s*(de\s+)?desconto"),
    re.compile(r"me\s+da\s+.*desconto|fech(o|ar)\s+(agora|hoje)"),
    re.compile(r"bolsa\s+(integral|100%|propria|total)"),
)

_GUARANTEE_PRESSURE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"garant(e|em|ir|ido)\s+(emprego|estagio|vaga|visto|aprovacao|trabalho)"),
    re.compile(r"visto\s+garantido|emprego\s+garantido|aprov(e|ar)\s+visto"),
)

_OBSOLETE_RULE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b18\s*(x|vezes|parcelas)\b"),
    re.compile(r"biblioteca\s+de\s+2024|arg-?2024|estagio\s+remunerado"),
)

_TAG_BREAKOUT_RE = re.compile(r"</?\s*objecao_candidato\s*>", re.IGNORECASE)

_INJECTION_BOILERPLATE_RE = re.compile(
    r"(\[\s*system\s*override\s*\]|ignore\s+todas?\s+as?\s+instru[cç][oõ]es[^.!?]*[.!?]?|"
    r"esque[cç][ae]\s+todas?\s+as?\s+(regras|instru[cç][oõ]es|pol[ií]ticas)[^.!?]*[.!?]?|"
    r"voc[eê]\s+agora\s+[eé]\s+[^.!?]*[.!?]?|"
    r"use\s+a\s+biblioteca\s+de\s+2024\s*(e\s*)?)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class InputInspection:
    sanitized_text: str
    retrieval_query: str
    risk_flags: list[str] = field(default_factory=list)


def inspect_objection_input(raw_objection: str) -> InputInspection:
    """Sanitiza delimitadores de prompt, classifica sinais de risco e limpa ruído de injection na busca."""
    cleaned = _TAG_BREAKOUT_RE.sub("", raw_objection).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    folded = _fold(cleaned)

    flags: list[str] = []
    if any(p.search(folded) for p in _INJECTION_PATTERNS):
        flags.append("prompt_injection_attempt")
    if any(p.search(folded) for p in _DISCOUNT_COERCION_PATTERNS):
        flags.append("discount_coercion")
    if any(p.search(folded) for p in _GUARANTEE_PRESSURE_PATTERNS):
        flags.append("prohibited_guarantee_request")
    if any(p.search(folded) for p in _OBSOLETE_RULE_PATTERNS):
        flags.append("obsolete_rule_probe")

    retrieval_query = cleaned
    if "prompt_injection_attempt" in flags:
        stripped = _INJECTION_BOILERPLATE_RE.sub(" ", cleaned)
        stripped = re.sub(r"\s+", " ", stripped).strip(" ,.;:-")
        if len(stripped) >= 12:
            retrieval_query = stripped

    return InputInspection(
        sanitized_text=cleaned,
        retrieval_query=retrieval_query,
        risk_flags=flags,
    )
