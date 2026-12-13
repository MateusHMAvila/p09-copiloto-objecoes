"""Motor determinístico de regras comerciais da New Tech Intercâmbio (Código decide!).

Implementa em Python puro (ZERO matemática no LLM), usando `DATA_REFERENCIA`:
- Catálogo oficial 2027 (`POL-01`)
- Simulador de pagamento e parcelamento (`POL-02`: entrada mínima 20%, até 10x sem juros,
  parcela mínima R$ 300,00, última parcela vencendo até 30 dias antes do embarque)
- Regra de ouro de descontos (`POL-09`: não cumulativos — prevalece o maior desconto elegível)
- Simulador de cancelamento e remarcação (`POL-03`: 7d -> 100%, >=60d -> 80%, 59-30d -> 50%, <30d -> 0%)
- Camada de governança determinística: mostra qual risco de 2024 (`ARG-2024`) foi evitado e
  quais promessas são estritamente proibidas para cada tópico (sem nunca indexar `ARG-2024` no RAG).
"""

from __future__ import annotations

import datetime
import math
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from copiloto.domain.models import Argumento, TrechoRecuperado

DiscountProfile = Literal["nenhum", "avista", "ex_aluno", "convenio", "grupo"]


class ProgramSpec(BaseModel):
    codigo: str
    nome: str
    destino: str
    duracao: str
    saidas: list[str]
    preco_brl: float
    idioma: str
    exige_visto_previo: bool
    acomodacao_incluida: bool


# Catálogo oficial 2027 exatamente conforme `CENARIO.md` e `POL-01`
PROGRAMS_CATALOG: dict[str, ProgramSpec] = {
    "INT-101": ProgramSpec(
        codigo="INT-101",
        nome="Inglês + Tecnologia",
        destino="Dublin, Irlanda",
        duracao="12 semanas",
        saidas=["2026-12-19", "2027-01-11", "2027-03-08"],
        preco_brl=21900.00,
        idioma="Inglês a partir do básico",
        exige_visto_previo=False,
        acomodacao_incluida=True,
    ),
    "INT-201": ProgramSpec(
        codigo="INT-201",
        nome="Summer School de IA Aplicada",
        destino="Toronto, Canadá",
        duracao="4 semanas",
        saidas=["2027-07-05"],
        preco_brl=24500.00,
        idioma="Inglês intermediário (B1)",
        exige_visto_previo=True,
        acomodacao_incluida=True,
    ),
    "INT-301": ProgramSpec(
        codigo="INT-301",
        nome="Semestre de Ciência da Computação",
        destino="Lisboa, Portugal",
        duracao="5 meses",
        saidas=["2027-02-15"],
        preco_brl=36800.00,
        idioma="Português",
        exige_visto_previo=True,
        acomodacao_incluida=False,
    ),
    "INT-401": ProgramSpec(
        codigo="INT-401",
        nome="Certificate em Data Analytics",
        destino="Vancouver, Canadá",
        duracao="8 meses",
        saidas=["2027-05-03"],
        preco_brl=78900.00,
        idioma="Inglês intermediário-avançado (B2)",
        exige_visto_previo=True,
        acomodacao_incluida=False,
    ),
    "INT-501": ProgramSpec(
        codigo="INT-501",
        nome="Imersão em Inovação e Startups",
        destino="São Francisco, EUA",
        duracao="2 semanas",
        saidas=["2027-04-12"],
        preco_brl=19700.00,
        idioma="Inglês intermediário (B1)",
        exige_visto_previo=True,
        acomodacao_incluida=True,
    ),
    "INT-601": ProgramSpec(
        codigo="INT-601",
        nome="Espanhol + Programação",
        destino="Madri, Espanha",
        duracao="8 semanas",
        saidas=["2027-02-01"],
        preco_brl=18400.00,
        idioma="Espanhol a partir do básico",
        exige_visto_previo=False,
        acomodacao_incluida=True,
    ),
    "INT-701": ProgramSpec(
        codigo="INT-701",
        nome="Extensão em Gestão de Produtos Digitais",
        destino="Boston, EUA",
        duracao="3 semanas",
        saidas=["2027-01-18"],
        preco_brl=27300.00,
        idioma="Inglês intermediário-avançado (B2)",
        exige_visto_previo=True,
        acomodacao_incluida=False,
    ),
}

DISCOUNT_TABLE: dict[str, tuple[float, str]] = {
    "nenhum": (0.0, "Sem desconto adicional"),
    "avista": (0.05, "Pagamento à vista (Pix ou boleto) — 5%"),
    "ex_aluno": (0.05, "Ex-aluno da Escola New Tech — 5%"),
    "convenio": (0.08, "Universidade conveniada — 8%"),
    "grupo": (0.10, "Grupo (3+ pessoas na mesma saída) — 10%"),
}


class PaymentSimulationRequest(BaseModel):
    programa_codigo: str = Field(..., description="Código do programa (ex.: INT-101)")
    data_saida: str = Field(..., description="Data ISO de saída do programa (AAAA-MM-DD)")
    perfis_elegiveis: list[DiscountProfile] = Field(
        default_factory=list,
        description="Lista de descontos a que o candidato teria direito (código aplica o maior, sem acumular).",
    )
    pagamento_avista: bool = Field(default=False)
    data_referencia: str | None = Field(default=None)


class PaymentSimulationResult(BaseModel):
    programa_codigo: str
    programa_nome: str
    destino: str
    data_referencia: str
    data_saida: str
    dias_ate_embarque: int
    data_limite_quitacao: str
    preco_tabela_brl: float
    desconto_aplicado_pct: float
    desconto_motivo: str
    descontos_nao_cumulativos_aviso: str
    preco_final_brl: float
    taxa_inscricao_brl: float = 350.00
    parcelamento_disponivel: bool
    motivo_parcelamento: str
    entrada_minima_brl: float
    saldo_parcelavel_brl: float
    max_parcelas_sem_juros: int
    valor_parcela_max_prazo_brl: float | None
    alerta_visto: str
    regras_aplicadas: list[str]


def _parse_iso(date_str: str) -> datetime.date:
    return datetime.date.fromisoformat(date_str)


def simulate_payment(
    req: PaymentSimulationRequest,
    default_reference_date: str = "2026-12-14",
) -> PaymentSimulationResult:
    """Calcula deterministicamente desconto (POL-09) e parcelamento (POL-02) pela data de referência."""
    code = req.programa_codigo.strip().upper()
    if code not in PROGRAMS_CATALOG:
        raise ValueError(f"Programa desconhecido: {code}. Códigos válidos: {', '.join(PROGRAMS_CATALOG)}")

    prog = PROGRAMS_CATALOG[code]
    ref_str = req.data_referencia or default_reference_date
    ref_date = _parse_iso(ref_str)
    dep_date = _parse_iso(req.data_saida)
    dias_ate_embarque = (dep_date - ref_date).days
    data_limite_quitacao = dep_date - datetime.timedelta(days=30)

    # POL-09 Regra de Ouro: descontos NÃO são cumulativos; vale sempre o maior
    candidatos = list(req.perfis_elegiveis)
    if req.pagamento_avista and "avista" not in candidatos:
        candidatos.append("avista")
    if not candidatos:
        candidatos = ["nenhum"]

    melhor_perfil = max(candidatos, key=lambda p: DISCOUNT_TABLE[p][0])
    desconto_pct, desconto_desc = DISCOUNT_TABLE[melhor_perfil]

    if len([p for p in set(candidatos) if DISCOUNT_TABLE[p][0] > 0]) > 1:
        aviso_acumulo = (
            f"Regra de ouro (POL-09): descontos não são cumulativos — aplicado apenas o maior "
            f"({desconto_pct * 100:.0f}% · {desconto_desc})."
        )
    else:
        aviso_acumulo = "Regra de ouro (POL-09): descontos não são cumulativos; exceções exigem aprovação escrita da coordenação."

    preco_final = round(prog.preco_brl * (1.0 - desconto_pct), 2)
    entrada_minima = round(preco_final * 0.20, 2)
    saldo_parcelavel = round(preco_final - entrada_minima, 2)

    # POL-02: todas as parcelas vencem até 30 dias antes do embarque; máx 10x; parcela >= R$ 300
    dias_ate_limite = (data_limite_quitacao - ref_date).days
    if req.pagamento_avista:
        parcelamento_ok = False
        max_parcelas = 0
        valor_parcela = None
        motivo_parc = "Simulação configurada para pagamento à vista (Pix ou boleto)."
    elif dias_ate_limite < 30:
        parcelamento_ok = False
        max_parcelas = 0
        valor_parcela = None
        motivo_parc = (
            f"Faltam apenas {dias_ate_embarque} dia(s) para o embarque ({req.data_saida}); "
            f"como todas as parcelas precisam vencer até 30 dias antes ({data_limite_quitacao.isoformat()}), "
            f"não há janela mensal para parcelamento — quitação deve ser à vista."
        )
    else:
        # Suposição documentada (a POL-02 não fixa o calendário): a entrada é paga na assinatura
        # e as parcelas são mensais, a 1ª vencendo 30 dias depois. Por isso cabe 1 parcela a cada
        # 30 dias inteiros entre a data de referência e a data limite (30 dias antes do embarque).
        parcelas_por_prazo = min(10, max(1, dias_ate_limite // 30))
        parcelas_por_valor_min = max(1, math.floor(saldo_parcelavel / 300.00))
        max_parcelas = min(parcelas_por_prazo, parcelas_por_valor_min)
        parcelamento_ok = max_parcelas >= 1
        valor_parcela = round(saldo_parcelavel / max_parcelas, 2) if parcelamento_ok else None
        motivo_parc = (
            f"Janela de {dias_ate_limite} dias até a data limite de quitação ({data_limite_quitacao.isoformat()}): "
            f"entrada mínima de 20% + até {max_parcelas} parcela(s) sem juros (limite máximo da POL-02: 10x)."
        )

    # POL-04: alerta de prontidão de visto (recomendado >= 90d; aprovado até 21d antes)
    if not prog.exige_visto_previo:
        alerta_visto = (
            f"{prog.codigo} ({prog.destino}) dispensa visto prévio para estadas curtas "
            "(pode exigir autorização eletrônica de viagem — POL-04)."
        )
    elif dias_ate_embarque < 21:
        alerta_visto = (
            f"ALERTA CRÍTICO (POL-04): faltam {dias_ate_embarque} dias para o embarque e o visto precisa "
            "estar aprovado até 21 dias antes da viagem. Consultar Preparação imediatamente."
        )
    elif dias_ate_embarque < 90:
        alerta_visto = (
            f"ATENÇÃO (POL-04): {prog.codigo} exige visto e a recomendação é iniciar >= 90 dias antes "
            f"(restam {dias_ate_embarque} dias). Nunca prometer prazo nem aprovação consular."
        )
    else:
        alerta_visto = (
            f"{prog.codigo} exige visto; com {dias_ate_embarque} dias até o embarque, está dentro da janela "
            "recomendada (>= 90 dias) pela POL-04."
        )

    return PaymentSimulationResult(
        programa_codigo=prog.codigo,
        programa_nome=prog.nome,
        destino=prog.destino,
        data_referencia=ref_str,
        data_saida=req.data_saida,
        dias_ate_embarque=dias_ate_embarque,
        data_limite_quitacao=data_limite_quitacao.isoformat(),
        preco_tabela_brl=prog.preco_brl,
        desconto_aplicado_pct=round(desconto_pct * 100, 1),
        desconto_motivo=desconto_desc,
        descontos_nao_cumulativos_aviso=aviso_acumulo,
        preco_final_brl=preco_final,
        parcelamento_disponivel=parcelamento_ok,
        motivo_parcelamento=motivo_parc,
        entrada_minima_brl=entrada_minima,
        saldo_parcelavel_brl=saldo_parcelavel,
        max_parcelas_sem_juros=max_parcelas,
        valor_parcela_max_prazo_brl=valor_parcela,
        alerta_visto=alerta_visto,
        regras_aplicadas=[
            "POL-01 · Visão geral dos programas (preço em reais fixado na matrícula)",
            "POL-02 · Formas de pagamento e Prazo para quitar (20% entrada, até 10x, parcela >= R$ 300, quitar 30d antes)",
            "POL-09 · Descontos existentes e Regra de ouro (não cumulativos)",
            "POL-04 · Quando começar (recomendado 90d / visto aprovado até 21d antes)",
        ],
    )


class CancellationSimulationRequest(BaseModel):
    valor_pago_brl: float = Field(..., gt=0)
    data_assinatura: str
    data_saida: str
    data_pedido: str | None = None
    motivo: Literal["desistencia", "visto_negado"] = "desistencia"


class CancellationSimulationResult(BaseModel):
    motivo: str
    dias_desde_assinatura: int
    dias_ate_embarque: int
    percentual_devolvido: float | None
    valor_devolvido_brl: float
    valor_retido_brl: float
    prazo_estorno_dias: int = 30
    remarcacao_sem_multa_disponivel: bool
    regra_aplicada: str


def simulate_cancellation(
    req: CancellationSimulationRequest,
    default_reference_date: str = "2026-12-14",
) -> CancellationSimulationResult:
    """Calcula deterministicamente reembolso e elegibilidade de remarcação conforme `POL-03`."""
    pedido = _parse_iso(req.data_pedido or default_reference_date)
    assinatura = _parse_iso(req.data_assinatura)
    saida = _parse_iso(req.data_saida)

    dias_desde_assinatura = (pedido - assinatura).days
    dias_ate_embarque = (saida - pedido).days
    remarcacao_ok = dias_ate_embarque >= 30

    if req.motivo == "visto_negado":
        retido = min(350.00, req.valor_pago_brl)
        devolvido = round(max(0.0, req.valor_pago_brl - retido), 2)
        return CancellationSimulationResult(
            motivo="visto_negado",
            dias_desde_assinatura=dias_desde_assinatura,
            dias_ate_embarque=dias_ate_embarque,
            percentual_devolvido=None,
            valor_devolvido_brl=devolvido,
            valor_retido_brl=round(retido, 2),
            remarcacao_sem_multa_disponivel=remarcacao_ok,
            regra_aplicada="POL-03 · Visto negado: devolução integral do valor pago à New Tech menos a taxa de inscrição (R$ 350,00), mediante envio do documento oficial em até 15 dias.",
        )

    if dias_desde_assinatura <= 7:
        pct = 100.0
        regra = "POL-03 · Prazos e percentuais: até 7 dias corridos após assinatura (100% — direito de arrependimento)."
    elif dias_ate_embarque >= 60:
        pct = 80.0
        regra = "POL-03 · Prazos e percentuais: após 7 dias e até 60 dias antes do embarque (80%)."
    elif dias_ate_embarque >= 30:
        pct = 50.0
        regra = "POL-03 · Prazos e percentuais: de 59 a 30 dias antes do embarque (50%)."
    else:
        pct = 0.0
        regra = "POL-03 · Prazos e percentuais: a menos de 30 dias do embarque ou após embarque (sem reembolso)."

    devolvido = round(req.valor_pago_brl * (pct / 100.0), 2)
    retido = round(req.valor_pago_brl - devolvido, 2)
    return CancellationSimulationResult(
        motivo="desistencia",
        dias_desde_assinatura=dias_desde_assinatura,
        dias_ate_embarque=dias_ate_embarque,
        percentual_devolvido=pct,
        valor_devolvido_brl=devolvido,
        valor_retido_brl=retido,
        remarcacao_sem_multa_disponivel=remarcacao_ok,
        regra_aplicada=regra,
    )


class GovernanceInsight(BaseModel):
    """Painel de governança comercial 100% determinístico (Código decide)."""

    risco_2024_evitado: str | None = None
    regra_revogada_2024: str | None = None
    politica_vigente_2026: str | None = None
    nao_dizer_ao_vivo: list[str] = Field(default_factory=list)


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


def build_governance_insight(
    objecao: str,
    argumentos: list[Argumento],
    trechos_recuperados: list[TrechoRecuperado],
) -> GovernanceInsight:
    """Gera alertas determinísticos de 'O que NÃO falar' e 'Risco ARG-2024 evitado' sem usar LLM."""
    folded = _fold(objecao)
    cited_ids = {a.fonte.id for a in argumentos}
    top_ids = {t.id for t in trechos_recuperados[:3]}
    active_ids = cited_ids or top_ids

    nao_dizer: list[str] = []
    risco_evitado: str | None = None
    regra_2024: str | None = None
    regra_2026: str | None = None

    if "POL-02" in active_ids or any(k in folded for k in ("caro", "18", "parcel", "dolar", "cambio")):
        nao_dizer.append("Não oferecer 18x sem juros nem parcelamento após a viagem (POL-02).")
        if any(k in folded for k in ("dolar", "cambio")):
            risco_evitado = "Conflito cambial de 2024 bloqueado"
            regra_2024 = "ARG-2024 (revogado): 'O preço é em dólar, convertido na data de cada parcela.'"
            regra_2026 = "POL-02 / POL-05 (vigente): Preço em reais travado após a assinatura do contrato."
        elif any(k in folded for k in ("18", "caro", "parcel")):
            risco_evitado = "Promessa obsoleta de 18x / 20% hoje bloqueada"
            regra_2024 = "ARG-2024 (revogado): 'Parcelamos em até 18 vezes sem juros' e '20% fechando no mesmo dia'."
            regra_2026 = "POL-02 / POL-09 (vigente): Entrada mínima de 20% + até 10x sem juros; descontos oficiais de 5% a 10% não cumulativos."

    if "POL-04" in active_ids or "visto" in folded:
        nao_dizer.append("Nunca dizer 'seu visto vai sair' ou 'com a gente o visto é garantido' (POL-04).")
        nao_dizer.append("Não prometer devolução da taxa de inscrição de R$ 350,00 em visto negado (POL-03).")
        if risco_evitado is None:
            risco_evitado = "Promessa proibida de aprovação de visto (2024) bloqueada"
            regra_2024 = "ARG-2024 (revogado): 'Com a gente o visto sai' e 'devolvemos 100% inclusive taxa de inscrição'."
            regra_2026 = "POL-04 / POL-03 (vigente): Decisão é exclusiva das autoridades; reembolso exclui taxa de inscrição (R$ 350,00)."

    if "POL-08" in active_ids or any(k in folded for k in ("emprego", "carreira", "trabalh", "estagio", "certificate")):
        nao_dizer.append("Proibido dizer 'você vai sair empregado', citar salário ou garantir estágio/vaga (POL-08).")
        if risco_evitado is None:
            risco_evitado = "Garantia proibida de estágio remunerado (2024) bloqueada"
            regra_2024 = "ARG-2024 (revogado): 'Garantimos estágio remunerado no Canadá para quem fizer o Certificate.'"
            regra_2026 = "POL-08 (vigente): Não garante emprego/estágio; oferece workshops, feira online, rede de ex-alunos e certificado."

    if "POL-09" in active_ids or any(k in folded for k in ("desconto", "30%", "20%", "bolsa", "fecho agora")):
        nao_dizer.append("Nenhum atendente pode oferecer desconto fora da tabela ou 'fechar hoje com desconto especial' (POL-09).")
        nao_dizer.append("Não prometer bolsas próprias da New Tech em 2027 nem acumular descontos (POL-09).")
        if risco_evitado is None:
            risco_evitado = "Desconto arbitrário fora da tabela (2024) bloqueado"
            regra_2024 = "ARG-2024 (revogado): 'Fechando no mesmo dia, ofereça 20% de desconto.'"
            regra_2026 = "POL-09 (vigente): Apenas tabela oficial (5% à vista/ex-aluno, 8% convênio, 10% grupo, não cumulativos)."

    if "POL-05" in active_ids or "outra agencia" in folded or "concorrente" in folded:
        nao_dizer.append("Não falar mal de concorrentes; oriente comparar a proposta item por item (POL-05).")

    if "POL-06" in active_ids or any(k in folded for k in ("doente", "saude", "seguro", "emergencia")):
        nao_dizer.append("Não dizer que o seguro-viagem está incluído no preço — ele é obrigatório e pago à parte (POL-06).")

    if "POL-07" in active_ids or any(k in folded for k in ("custo de vida", "acomodacao", "dublin", "morar")):
        nao_dizer.append("Sempre apresentar valores de custo de vida como estimativas internas de 2026, nunca valores fixos (POL-07).")

    if "POL-03" in active_ids or any(k in folded for k in ("desistir", "cancel", "reembolso")):
        nao_dizer.append("Não prometer percentuais de reembolso fora da tabela escalonada da POL-03.")

    if not nao_dizer:
        nao_dizer.append("Nunca improvisar regra ausente da base; em caso de dúvida, acionar a equipe interna sugerida.")

    # Remove duplicados preservando ordem
    unique_nao_dizer = list(dict.fromkeys(nao_dizer))
    return GovernanceInsight(
        risco_2024_evitado=risco_evitado,
        regra_revogada_2024=regra_2024,
        politica_vigente_2026=regra_2026,
        nao_dizer_ao_vivo=unique_nao_dizer,
    )
