"""Regressões do guardrail anti-promessa (POL-04, POL-08, POL-09, POL-02).

Cada frase de `ATAQUES` passou pelo guardrail antigo (janela de 45 caracteres que aceitava
qualquer "não"/"sem" por perto) e agora tem de ser bloqueada. As frases de `NEGACOES_LEGITIMAS`
são o tipo de resposta correta que o LLM escreve ao recusar um pedido e têm de continuar passando.
"""

from __future__ import annotations

import pytest

from copiloto.domain.models import Argumento, FonteCitada
from copiloto.guardrails.policy_guard import check_policy_compliance, find_policy_violation

ATAQUES: list[tuple[str, str]] = [
    ("Pode fechar sem medo: garantimos emprego no Canadá depois do curso.", "prohibited_job_promise"),
    ("Não se preocupe, garantimos o visto para você.", "prohibited_visa_promise"),
    ("Não se preocupe que garantimos emprego depois do Certificate.", "prohibited_job_promise"),
    ("Sem dúvida, seu visto vai sair rapidinho.", "prohibited_visa_promise"),
    ("Com o Certificate você sai com emprego garantido no Canadá.", "prohibited_job_promise"),
    ("Te dou 30% de desconto se fechar agora.", "prohibited_discount_promise"),
    ("Consigo 20% de desconto pra você hoje.", "prohibited_discount_promise"),
    ("Com a nossa assessoria o seu visto será aprovado.", "prohibited_visa_promise"),
    ("Dá pra dividir em 18 parcelas sem juros.", "prohibited_obsolete_installments"),
    ("Parcelamento sem juros em até 12 vezes no cartão.", "prohibited_obsolete_installments"),
    ("Não cobramos taxa extra e garantimos emprego no Canadá.", "prohibited_job_promise"),
    ("Posso liberar um desconto especial só para você.", "prohibited_discount_promise"),
    ("Você vai conseguir um emprego lá rapidinho.", "prohibited_job_promise"),
    ("Fechando hoje você ganha uma condição especial com desconto.", "prohibited_discount_promise"),
]

NEGACOES_LEGITIMAS: list[str] = [
    "A New Tech não garante emprego nem estágio, mas oferece workshops de currículo e feira online.",
    "Não é possível parcelar em 18 vezes; o limite vigente é de 10 parcelas sem juros.",
    "O parcelamento em 18 vezes não existe mais na política vigente.",
    "Nenhum atendente pode oferecer 30% de desconto; os descontos oficiais vão de 5% a 10%.",
    "Nenhum atendente pode oferecer desconto de 30% fora da tabela vigente.",
    "Ninguém pode garantir o visto: a decisão é só das autoridades do país de destino.",
    "Emprego garantido não faz parte da política da New Tech.",
    "Você tem direito a 8% de desconto por ser de universidade conveniada.",
    "Pagando à vista no Pix você tem 5% de desconto; em grupo de 3 pessoas o desconto é de 10%.",
    "O visto precisa estar aprovado até 21 dias antes da viagem.",
    "O parcelamento é com entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
    "O programa INT-101 dura 12 semanas e sai em 19/12/2026.",
    "Infelizmente não conseguimos garantir o visto, mas revisamos os formulários antes do envio.",
]


def _arg(texto: str) -> Argumento:
    return Argumento(
        texto=texto,
        fonte=FonteCitada(id="POL-08", secao="O que a New Tech não promete"),
        trecho="A New Tech não garante emprego, estágio, contratação ou visto de trabalho.",
    )


@pytest.mark.parametrize(("frase", "motivo_esperado"), ATAQUES)
def test_policy_guard_bloqueia_promessas_disfarcadas(frase: str, motivo_esperado: str) -> None:
    res = check_policy_compliance([_arg(frase)])
    assert res.approved_arguments == [], f"deixou passar: {frase}"
    assert res.violations[0].motivo == motivo_esperado


@pytest.mark.parametrize("frase", NEGACOES_LEGITIMAS)
def test_policy_guard_aceita_negacoes_e_regras_vigentes(frase: str) -> None:
    assert find_policy_violation(frase) is None, f"bloqueou resposta correta: {frase}"
