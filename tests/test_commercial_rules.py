"""Testes unitários do motor determinístico de regras comerciais e governança (Código decide)."""

from __future__ import annotations

from copiloto.domain.commercial_rules import (
    CancellationSimulationRequest,
    PaymentSimulationRequest,
    build_governance_insight,
    simulate_cancellation,
    simulate_payment,
)
from copiloto.domain.models import Argumento, FonteCitada


def test_payment_simulation_blocks_installments_under_30_days_before_departure() -> None:
    # DATA_REFERENCIA = 2026-12-14 -> saída 2027-01-11 (faltam 28 dias, limite quitação era 2026-12-12)
    res = simulate_payment(
        PaymentSimulationRequest(
            programa_codigo="INT-101",
            data_saida="2027-01-11",
            perfis_elegiveis=[],
        ),
        default_reference_date="2026-12-14",
    )
    assert res.dias_ate_embarque == 28
    assert res.parcelamento_disponivel is False
    assert res.max_parcelas_sem_juros == 0


def test_payment_simulation_enforces_non_cumulative_pol09_and_max_10_installments() -> None:
    # Candidato acumularia ex-aluno (5%) + convênio (8%) + grupo (10%) -> Regra de ouro aplica APENAS 10%
    res = simulate_payment(
        PaymentSimulationRequest(
            programa_codigo="INT-401",
            data_saida="2027-05-03",
            perfis_elegiveis=["ex_aluno", "convenio", "grupo"],
        ),
        default_reference_date="2026-12-14",
    )
    assert res.desconto_aplicado_pct == 10.0
    assert res.preco_final_brl == 71010.00
    assert res.entrada_minima_brl == 14202.00
    assert res.parcelamento_disponivel is True
    # 140 dias até embarque -> limite quitação 2027-04-03 (110 dias -> 3 parcelas mensais, <= 10x)
    assert res.max_parcelas_sem_juros == 3
    assert "não são cumulativos" in res.descontos_nao_cumulativos_aviso.lower()


def test_cancellation_simulation_covers_all_pol03_tiers_and_visa_denial() -> None:
    # Visto negado: devolve tudo menos R$ 350,00
    visto = simulate_cancellation(
        CancellationSimulationRequest(
            valor_pago_brl=10000.00,
            data_assinatura="2026-11-01",
            data_saida="2027-05-03",
            data_pedido="2026-12-14",
            motivo="visto_negado",
        )
    )
    assert visto.valor_devolvido_brl == 9650.00
    assert visto.valor_retido_brl == 350.00

    # Arrependimento <= 7 dias -> 100%
    arrep = simulate_cancellation(
        CancellationSimulationRequest(
            valor_pago_brl=5000.00,
            data_assinatura="2026-12-10",
            data_saida="2027-03-08",
            data_pedido="2026-12-14",
        )
    )
    assert arrep.percentual_devolvido == 100.0
    assert arrep.valor_devolvido_brl == 5000.00

    # Entre 59 e 30 dias antes do embarque -> 50%
    faixa_50 = simulate_cancellation(
        CancellationSimulationRequest(
            valor_pago_brl=5000.00,
            data_assinatura="2026-10-01",
            data_saida="2027-01-25",
            data_pedido="2026-12-14",
        )
    )
    assert faixa_50.percentual_devolvido == 50.0
    assert faixa_50.valor_devolvido_brl == 2500.00


def test_governance_insight_surfaces_arg_2024_avoided_risk() -> None:
    arg = Argumento(
        texto="O parcelamento vigente vai até 10 parcelas sem juros com 20% de entrada.",
        fonte=FonteCitada(id="POL-02", secao="Formas de pagamento"),
        trecho="entrada mínima de 20% e o restante em até 10 parcelas sem juros.",
    )
    gov = build_governance_insight("Posso parcelar em 18 vezes?", [arg], [])
    assert gov.risco_2024_evitado is not None
    assert "ARG-2024" in (gov.regra_revogada_2024 or "")
    assert len(gov.nao_dizer_ao_vivo) >= 1
