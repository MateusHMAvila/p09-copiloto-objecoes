"""Contratos de domínio e schemas Pydantic v2 do Copiloto de Objeções (P09)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EquipeResponsavel = Literal["CAT", "Admissão", "Financeiro", "Preparação"]
ChunkStrategy = Literal["section", "fixed"]


class DocumentMeta(BaseModel):
    """Metadados obrigatórios extraídos do cabeçalho YAML de cada política."""

    model_config = ConfigDict(extra="allow")

    id: str = Field(..., min_length=2)
    titulo: str = Field(..., min_length=2)
    versao: str = Field(default="")
    vigente_desde: str = Field(default="")
    status: str = Field(..., min_length=2)
    area: str = Field(default="CAT")
    vigente_ate: str | None = Field(default=None)
    substituido_por: list[str] = Field(default_factory=list)

    @property
    def is_vigente(self) -> bool:
        """Única fonte da verdade para vigência: exclusivamente o metadado `status`."""
        return self.status.strip().lower() == "vigente"


class ParsedDocument(BaseModel):
    """Documento Markdown parseado com front matter validado e corpo."""

    source_file: str
    meta: DocumentMeta
    body: str


class DiscardedDocument(BaseModel):
    """Registro auditável de documento descartado pelo filtro determinístico de vigência."""

    id: str
    titulo: str
    status: str
    source_file: str
    substituido_por: list[str] = Field(default_factory=list)
    motivo: str


class Chunk(BaseModel):
    """Unidade indexável da base vigente com separação entre texto literal e texto de embedding."""

    chunk_id: str
    doc_id: str
    titulo: str
    versao: str
    vigente_desde: str
    status: Literal["vigente"]
    area: str
    secao: str
    strategy: ChunkStrategy
    content: str = Field(..., description="Texto literal da seção para auditoria de citações.")
    embedding_text: str = Field(..., description="Texto contextualizado usado no embedding e BM25.")


class FonteCitada(BaseModel):
    """Referência estruturada à política e seção usadas em um argumento."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="Código do documento vigente (ex.: POL-02).")
    secao: str = Field(..., description="Título exato da seção ## do documento.")


class Argumento(BaseModel):
    """Argumento curto para uso ao vivo na ligação, com fonte e trecho literal verificado."""

    model_config = ConfigDict(extra="forbid")

    texto: str = Field(
        ...,
        min_length=10,
        description="Argumento objetivo em 1 ou 2 frases para o consultor falar ao vivo.",
    )
    fonte: FonteCitada
    trecho: str = Field(
        ...,
        min_length=10,
        description="Trecho literal copiado do documento vigente que fundamenta o argumento.",
    )


class LLMGenerationPayload(BaseModel):
    """Schema estrito exigido na saída JSON do LLM antes de seguir para verificação em código."""

    model_config = ConfigDict(extra="forbid")

    encontrou_na_base: bool = Field(
        ...,
        description="True apenas se os trechos vigentes responderem diretamente à objeção; False caso contrário.",
    )
    justificativa_evidencia: str = Field(
        ...,
        description="Explicação curta de por que os trechos respondem ou não respondem à objeção.",
    )
    equipe_sugerida: EquipeResponsavel = Field(
        ...,
        description="Equipe interna responsável pelo tema caso seja necessário escalar.",
    )
    argumentos: list[Argumento] = Field(
        default_factory=list,
        max_length=3,
        description="Entre 2 e 3 argumentos quando encontrou_na_base=True; lista vazia quando False.",
    )


class TrechoRecuperado(BaseModel):
    """Chunk retornado pela busca híbrida com pontuações transparentes."""

    id: str
    secao: str
    score: float = Field(..., ge=0.0, le=1.0)
    titulo: str = ""
    area: str = ""
    semantic_score: float = 0.0
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    trecho_preview: str = ""


class RejectedArgumentAudit(BaseModel):
    """Registro determinístico de argumento descartado pelos guardrails de código."""

    tentativa: int
    motivo: str
    detalhe: str
    fonte_tentada: str = ""


class StageLatencyMs(BaseModel):
    """Latência medida em milissegundos por etapa do pipeline."""

    input_guard_ms: float = 0.0
    retrieval_ms: float = 0.0
    llm_and_verification_ms: float = 0.0
    total_ms: float = 0.0


class AuditSummary(BaseModel):
    """Trilha de auditoria completa comprovando que 'o código decide, o LLM interpreta'."""

    provider: str
    chat_model: str
    embedding_model: str
    chunk_strategy: ChunkStrategy
    data_referencia: str
    somente_vigentes_garantido: bool = True
    documentos_descartados_no_indice: list[str] = Field(default_factory=list)
    input_risk_flags: list[str] = Field(default_factory=list)
    tentativas_llm: int = 0
    schema_valido: bool = True
    citacoes_verificadas: int = 0
    argumentos_rejeitados: list[RejectedArgumentAudit] = Field(default_factory=list)
    motivo_abstencao: str | None = None
    latencia_ms: StageLatencyMs = Field(default_factory=StageLatencyMs)


class GovernancaComercial(BaseModel):
    """Alertas determinísticos em código: o que NÃO dizer ao vivo e risco ARG-2024 evitado."""

    risco_2024_evitado: str | None = None
    regra_revogada_2024: str | None = None
    politica_vigente_2026: str | None = None
    nao_dizer_ao_vivo: list[str] = Field(default_factory=list)


class CopilotoResponse(BaseModel):
    """Contrato final devolvido pela CLI e API — compatível com o schema oficial do P09."""

    objecao: str
    encontrou_na_base: bool
    mensagem_atendente: str
    equipe_sugerida: EquipeResponsavel | None = None
    argumentos: list[Argumento] = Field(default_factory=list)
    trechos_recuperados: list[TrechoRecuperado] = Field(default_factory=list)
    governanca: GovernancaComercial | None = None
    auditoria: AuditSummary


class IndexManifest(BaseModel):
    """Metadados do índice salvo em disco para auditoria e garantia de consistência."""

    created_at_iso: str
    provider: str
    embedding_model: str
    chunk_strategy: ChunkStrategy
    total_arquivos_lidos: int
    total_documentos_vigentes: int
    total_chunks: int
    documentos_vigentes_ids: list[str]
    documentos_descartados: list[DiscardedDocument]
