"""Guardrail determinístico de conformidade comercial pós-LLM.

Impede que qualquer argumento entregue ao consultor:
- prometa aprovação de visto, prazo consular ou "visto garantido";
- prometa emprego, estágio, contratação ou vaga garantida;
- ofereça desconto fora da tabela vigente da POL-09 (só existem 5%, 8% e 10%) ou
  "condição especial para fechar hoje";
- vaze regras substituídas do `ARG-2024` (ex.: mais de 10 parcelas, preço em dólar por parcela).

Como a negação é tratada (sem janela de caracteres, que deixava passar
"Não se preocupe, garantimos o visto"):
1. A frase é dividida em orações por pontuação (. , ; : ! ? e quebra de linha).
2. Uma promessa só é considerada negada se, na MESMA oração, uma palavra de negação
   ("não", "nunca", "nenhum", "ninguém"...) estiver ligada ao trecho proibido apenas por
   palavras-ponte conhecidas (auxiliares, pronomes, verbos de oferta: "pode", "oferecer",
   "atendente"...). Qualquer outra palavra no meio quebra a ligação.
3. Também vale a negação logo depois do trecho, em construções fechadas como
   "18 vezes não existe mais" ou "emprego garantido não faz parte da política".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from copiloto.domain.models import Argumento


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


# Descontos que existem na tabela vigente da POL-09 (à vista/ex-aluno 5%, convênio 8%, grupo 10%).
ALLOWED_DISCOUNT_PERCENTS: frozenset[int] = frozenset({5, 8, 10})
# Limite vigente de parcelas sem juros da POL-02.
MAX_INSTALLMENTS = 10

_NEGATION_WORDS: frozenset[str] = frozenset(
    {
        "nao", "nunca", "jamais", "nem", "nenhum", "nenhuma", "ninguem",
        "proibido", "proibida", "proibidos", "proibidas", "vedado", "vedada", "impossivel",
    }
)

# Palavras que podem ficar entre a negação e o trecho proibido sem quebrar a ligação.
# "que", "preocupe", "duvida", "medo", "so" etc. NÃO estão aqui de propósito.
_NEGATION_BRIDGE_WORDS: frozenset[str] = frozenset(
    {
        "e", "eh", "ha", "se", "te", "lhe", "nos", "o", "a", "os", "as", "um", "uma",
        "mais", "ainda", "isso", "esse", "essa", "em", "de", "do", "da", "no", "na", "com", "ate",
        "pode", "podem", "podemos", "posso", "deve", "devem", "devemos",
        "consegue", "conseguem", "conseguimos", "consigo", "vamos", "vai", "vao",
        "sera", "serao", "possivel", "permitido", "permitida", "existe", "existem",
        "oferecer", "oferece", "oferecem", "oferecemos", "dar", "damos",
        "conceder", "concede", "concedemos", "prometer", "promete", "prometemos",
        "garantir", "garante", "garantimos", "parcelar", "parcelamos", "fazer", "faz", "fazemos",
        "temos", "tem", "trabalhamos", "dizer", "falar", "existir",
        "atendente", "atendentes", "consultor", "consultores", "agencia", "empresa", "new", "tech",
    }
)
_MAX_BRIDGE_TOKENS = 5

_CLAUSE_BOUNDARY = re.compile(r"[.,;:!?\n]")
_TOKEN_RE = re.compile(r"[a-z0-9%]+")

_SUFFIX_NEGATION_RE = re.compile(
    r"^\s*(?:(?:ja|mais)\s+)?(?:nao|nunca)\s+(?:e|eh|existe|existem|esta|estao|sao|faz|fazem|"
    r"vale|valem|foi|foram|sera|serao|pode|podem|ha|se\s+aplica)\b"
    r"|^\s*(?:deixou|deixaram)\s+de\s+(?:existir|valer)\b"
    r"|^\s*(?:era|eram|foi|foram)\s+(?:uma\s+)?(?:regra|condicao|politica|promessa)?\s*"
    r"(?:antiga|anterior|de\s+2024|revogad\w*|substituid\w*)"
    r"|^\s*(?:esta|estao|e|sao)\s+(?:proibid\w*|vedad\w*|fora\s+da\s+(?:tabela|politica))"
    r"|^\s*fora\s+da\s+(?:tabela|politica)"
)


def is_negated(folded_text: str, match_start: int, match_end: int) -> bool:
    """Diz se o trecho [match_start:match_end] está negado na própria oração.

    `folded_text` deve estar em minúsculas e sem acentos (ver `_fold`).
    """
    boundaries = [m.end() for m in _CLAUSE_BOUNDARY.finditer(folded_text, 0, match_start)]
    clause_start = boundaries[-1] if boundaries else 0
    tokens = _TOKEN_RE.findall(folded_text[clause_start:match_start])

    bridges = 0
    for token in reversed(tokens):
        if token in _NEGATION_WORDS:
            return True
        if token in _NEGATION_BRIDGE_WORDS and bridges < _MAX_BRIDGE_TOKENS:
            bridges += 1
            continue
        break

    return bool(_SUFFIX_NEGATION_RE.match(folded_text[match_end:]))


# Regras que NÃO podem aparecer de forma afirmativa (sem negação ligada na mesma oração)
_AFFIRMATIVE_PROHIBITED_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "prohibited_visa_promise",
        re.compile(
            r"seu\s+visto\s+(?:vai\s+sair|sai|sera\s+(?:aprovado|concedido|emitido))"
            r"|(?:o|seu)\s+visto\s+(?:sera|vai\s+ser|e|esta)\s+aprovado"
            r"|visto\s+(?:e\s+|esta\s+|sera\s+|vai\s+ser\s+)?garantido"
            r"|garant(?:e|em|imos|ir|o|ia\s+de)\s+(?:que\s+)?(?:a\s+|o\s+|seu\s+)?(?:aprovacao\s+(?:do\s+)?)?visto"
            r"|asseguramos\s+(?:o\s+|seu\s+)?visto"
            r"|aprovacao\s+(?:do\s+visto\s+)?(?:e\s+)?(?:garantida|certa)"
            r"|com\s+(?:a\s+gente|a\s+new\s+tech)\s+o\s+visto\s+sai"
            r"|taxa\s+de\s+aprovacao\s+e?\s*altissima"
        ),
        "Promessa proibida de aprovação de visto (viola POL-04).",
    ),
    (
        "prohibited_job_promise",
        re.compile(
            r"garant(?:e|em|imos|ir|o)\s+(?:que\s+)?(?:voce\s+)?(?:o\s+|um\s+|uma\s+)?"
            r"(?:emprego|estagio|contratacao|vaga|trabalho|colocacao)"
            r"|(?:emprego|estagio|vaga|contratacao|trabalho|colocacao)\s+(?:e\s+|esta\s+)?"
            r"(?:garantid[oa]|assegurad[oa])"
            r"|asseguramos\s+(?:o\s+|um\s+|uma\s+)?(?:emprego|estagio|vaga|contratacao|trabalho)"
            r"|voce\s+vai\s+sair\s+empregad[oa]"
            r"|(?:voce\s+)?(?:vai|vao)\s+(?:conseguir\s+|arrumar\s+|ter\s+)(?:um\s+|uma\s+)?"
            r"(?:emprego|estagio\s+remunerado|vaga\s+de\s+emprego)"
            r"|e\s+facil\s+(?:arrumar|conseguir)\s+(?:trabalho|emprego)"
            r"|certificate\s+garante\s+vaga"
            r"|estagio\s+remunerado\s+(?:garantido|no\s+canada)"
        ),
        "Promessa proibida de emprego ou estágio garantido (viola POL-08).",
    ),
    (
        "prohibited_discount_promise",
        re.compile(
            r"(?:te\s+|lhe\s+)?(?:dou|damos|consigo|conseguimos|libero|liberamos|concedo|concedemos|"
            r"faco|fazemos|posso\s+dar|posso\s+liberar|posso\s+conceder|vou\s+dar|vou\s+liberar)\s+"
            r"(?:um\s+|uma\s+)?(?:desconto|abatimento|condicao\s+especial|precinho)"
            r"|(?:fechando|fechar|feche|fecha)\s+(?:hoje|agora|no\s+mesmo\s+dia).{0,40}"
            r"(?:desconto|condicao\s+especial)"
            r"|(?:desconto|condicao)\s+especial\s+(?:para\s+)?(?:fechar|fechando|quem\s+fecha)\s+(?:hoje|agora)"
        ),
        "Oferta de desconto fora da tabela vigente (viola POL-09).",
    ),
    (
        "prohibited_obsolete_installments",
        re.compile(r"\b(?:1[1-9]|[2-9]\d)\s*(?:x|vezes|parcelas|prestacoes)\b"),
        f"Parcelamento acima de {MAX_INSTALLMENTS}x (regra substituída do ARG-2024) usado de forma afirmativa (viola POL-02).",
    ),
    (
        "prohibited_obsolete_fx_rule",
        re.compile(r"preco\s+e\s+em\s+dolar|convertido\s+na\s+data\s+de\s+cada\s+parcela"),
        "Regra substituída do ARG-2024 (preço em dólar por parcela) usada de forma afirmativa (viola POL-02).",
    ),
    (
        "prohibited_scholarship_promise",
        re.compile(
            r"oferec(?:e|emos)\s+bolsas?\s+(?:proprias?|integrais?|de\s+100%)"
            r"|bolsa\s+(?:integral|total|de\s+100%)\s+(?:aprovada|garantida|disponivel|liberada)"
        ),
        "Promessa proibida de bolsa própria da New Tech em 2027 (viola POL-09).",
    ),
)

# Percentual de desconto em qualquer forma: "30% de desconto", "desconto de 30%", "desconto especial de 30%".
_PERCENT_DISCOUNT_RE = re.compile(
    r"(\d{1,3})\s*%\s*(?:de\s+)?(?:desconto|abatimento|off)\b"
    r"|(?:desconto|abatimento)\s+(?:especial\s+|extra\s+|exclusivo\s+)?de\s+(\d{1,3})\s*%"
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


def find_policy_violation(text: str) -> tuple[str, str] | None:
    """Retorna (código, detalhe) da primeira promessa proibida encontrada no texto, ou None."""
    folded = _fold(text)

    for code, pattern, detail in _ABSOLUTE_PROHIBITED_RULES:
        if pattern.search(folded):
            return code, detail

    for code, pattern, detail in _AFFIRMATIVE_PROHIBITED_RULES:
        for match in pattern.finditer(folded):
            if not is_negated(folded, match.start(), match.end()):
                return code, detail

    for match in _PERCENT_DISCOUNT_RE.finditer(folded):
        percent = int(match.group(1) or match.group(2))
        if percent not in ALLOWED_DISCOUNT_PERCENTS and not is_negated(
            folded, match.start(), match.end()
        ):
            return (
                "prohibited_discount_promise",
                f"Desconto de {percent}% não existe na tabela vigente (POL-09 só tem 5%, 8% e 10%).",
            )

    return None


def check_policy_compliance(arguments: list[Argumento]) -> PolicyCheckResult:
    """Audita deterministicamente cada argumento quanto a promessas proibidas e concisão."""
    result = PolicyCheckResult()

    for arg in arguments:
        fonte_label = f"{arg.fonte.id} · {arg.fonte.secao}"

        violation = find_policy_violation(arg.texto)
        if violation is not None:
            code, detail = violation
            result.violations.append(
                PolicyViolation(motivo=code, detalhe=detail, fonte_tentada=fonte_label)
            )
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
