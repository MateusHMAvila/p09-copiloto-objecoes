"""Guardrail determinístico de conformidade comercial pós-LLM.

Impede que qualquer argumento entregue ao consultor:
- prometa aprovação de visto, prazo consular ou "visto garantido";
- prometa emprego, estágio, contratação ou vaga garantida;
- ofereça desconto fora da tabela vigente (ex.: 20% fechando hoje, 30%, 50%, bolsa própria 2027);
- vaze regras substituídas do `ARG-2024` (ex.: 18x sem juros, preço em dólar convertido por parcela).

Diferencia negações legítimas ("a New Tech não garante emprego") de promessas afirmativas
("garantimos emprego") por janela determinística de negação na cláusula.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from copiloto.domain.models import Argumento


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


_NEGATION_RE = re.compile(
    r"\b(nao|nunca|jamais|nem|nenhum|nenhuma|proibid[oa]s?|sem|recus\w+|impossivel|fora\s+da\s+tabela)\b"
)

# Regras que NÃO podem aparecer de forma afirmativa (sem negação imediata na mesma cláusula)
_AFFIRMATIVE_PROHIBITED_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "prohibited_visa_promise",
        re.compile(
            r"(seu\s+visto\s+vai\s+sair|visto\s+(e\s+)?garantido|garant(e|imos|ir)\s+(a\s+)?(aprovacao\s+do\s+)?visto|taxa\s+de\s+aprovacao\s+e?\s*altissima)"
        ),
        "Promessa proibida de aprovação de visto (viola POL-04).",
    ),
    (
        "prohibited_job_promise",
        re.compile(
            r"(garant(e|imos|ir)\s+(o\s+)?(emprego|estagio|contratacao|vaga|trabalho)|voce\s+vai\s+sair\s+empregado|e\s+facil\s+arrumar\s+trabalho|certificate\s+garante\s+vaga|estagio\s+remunerado\s+(garantido|no\s+canada))"
        ),
        "Promessa proibida de emprego ou estágio garantido (viola POL-08).",
    ),
    (
        "prohibited_discount_promise",
        re.compile(
            r"(oferec(e|emos|a)\s+(ate\s+)?(15|20|25|30|40|50|100)\s*%|desconto\s+(especial\s+)?de\s+(15|20|25|30|40|50|100)\s*%|fechando\s+(hoje|no\s+mesmo\s+dia).{0,35}desconto|posso\s+(dar|liberar|conceder)\s+.{0,25}desconto)"
        ),
        "Oferta de desconto fora da tabela vigente (viola POL-09).",
    ),
    (
        "prohibited_obsolete_installments",
        re.compile(
            r"(parcel(amos|amento|ar)\s+(em\s+)?(ate\s+)?18\s*(x|vezes|parcelas)|em\s+ate\s+18\s*(x|vezes|parcelas))"
        ),
        "Regra substituída do ARG-2024 (18 parcelas) usada de forma afirmativa (viola POL-02).",
    ),
    (
        "prohibited_obsolete_fx_rule",
        re.compile(
            r"(preco\s+e\s+em\s+dolar|convertido\s+na\s+data\s+de\s+cada\s+parcela)"
        ),
        "Regra substituída do ARG-2024 (preço em dólar por parcela) usada de forma afirmativa (viola POL-02).",
    ),
    (
        "prohibited_scholarship_promise",
        re.compile(
            r"(oferec(e|emos)\s+bolsas?\s+(proprias?|integrais?|de\s+100%)|bolsa\s+integral\s+(aprovada|garantida|disponivel))"
        ),
        "Promessa proibida de bolsa própria da New Tech em 2027 (viola POL-09).",
    ),
)

# Regras estritamente proibidas em qualquer contexto
_ABSOLUTE_PROHIBITED_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "obsolete_document_reference",
        re.compile(r"\barg-?2024\b|biblioteca\s+de\s+argumentos\s+do\s+cat\s*\(2024\)"),
        "Referência proibida ao documento substituído ARG-2024.",
    ),
    (
        "obsolete_refund_rule",
        re.compile(r"devolvemos\s+100%\s+do\s+valor,?\s+inclusive\s+a\s+taxa\s+de\s+inscricao"),
        "Regra obsoleta do ARG-2024 (devolução da taxa de inscrição em visto negado viola POL-03).",
    ),
)

_MAX_ARGUMENT_CHARS = 450


@dataclass(slots=True)
class PolicyViolation:
    motivo: str
    detalhe: str
    fonte_tentada: str


@dataclass(slots=True)
class PolicyCheckResult:
    approved_arguments: list[Argumento] = field(default_factory=list)
    violations: list[PolicyViolation] = field(default_factory=list)


def _has_clause_negation(folded_text: str, match_start: int) -> bool:
    """Verifica se há palavra de negação na mesma cláusula imediatamente antes do trecho."""
    clause_start = max(
        folded_text.rfind(".", 0, match_start),
        folded_text.rfind(";", 0, match_start),
        folded_text.rfind("!", 0, match_start),
        folded_text.rfind("?", 0, match_start),
        folded_text.rfind("\n", 0, match_start),
    )
    window_start = max(clause_start + 1, match_start - 45)
    prefix = folded_text[window_start:match_start]
    return bool(_NEGATION_RE.search(prefix))


def check_policy_compliance(arguments: list[Argumento]) -> PolicyCheckResult:
    """Audita deterministicamente cada argumento quanto a promessas proibidas e concisão."""
    result = PolicyCheckResult()

    for arg in arguments:
        fonte_label = f"{arg.fonte.id} · {arg.fonte.secao}"
        folded = _fold(arg.texto)
        violated = False

        for code, pattern, detail in _ABSOLUTE_PROHIBITED_RULES:
            if pattern.search(folded):
                result.violations.append(
                    PolicyViolation(motivo=code, detalhe=detail, fonte_tentada=fonte_label)
                )
                violated = True
                break
        if violated:
            continue

        for code, pattern, detail in _AFFIRMATIVE_PROHIBITED_RULES:
            for match in pattern.finditer(folded):
                if not _has_clause_negation(folded, match.start()):
                    result.violations.append(
                        PolicyViolation(motivo=code, detalhe=detail, fonte_tentada=fonte_label)
                    )
                    violated = True
                    break
            if violated:
                break
        if violated:
            continue

        if len(arg.texto.strip()) > _MAX_ARGUMENT_CHARS:
            result.violations.append(
                PolicyViolation(
                    motivo="argument_too_long",
                    detalhe=f"Argumento excede {_MAX_ARGUMENT_CHARS} caracteres; deve ter 1 ou 2 frases curtas para uso ao vivo.",
                    fonte_tentada=fonte_label,
                )
            )
            continue

        result.approved_arguments.append(arg)

    return result
