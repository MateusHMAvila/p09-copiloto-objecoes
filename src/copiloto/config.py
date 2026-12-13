"""Configurações tipadas do Copiloto de Objeções (P09)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


class ConfigurationError(RuntimeError):
    """Erro claro quando falta configuração essencial (ex.: chave de API)."""


class Settings(BaseSettings):
    """Configurações carregadas de `.env` e variáveis de ambiente."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["auto", "gemini", "openai"] = Field(default="auto")

    gemini_api_key: str = Field(default="")
    gemini_chat_model: str = Field(default="gemini-3.5-flash")
    gemini_embedding_model: str = Field(default="gemini-embedding-001")
    gemini_embedding_dimensions: int = Field(default=768, ge=128, le=3072)

    openai_api_key: str = Field(default="")
    openai_chat_model: str = Field(default="gpt-4o-mini")
    openai_embedding_model: str = Field(default="text-embedding-3-small")

    data_referencia: str = Field(default="2026-12-14")
    retrieval_top_k: int = Field(default=6, ge=1, le=15)
    min_semantic_score: float = Field(default=0.28, ge=0.0, le=1.0)
    min_hybrid_score: float = Field(default=0.25, ge=0.0, le=1.0)
    max_llm_retries: int = Field(default=2, ge=0, le=5)

    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8000, ge=1, le=65535)

    project_root: Path = Field(default_factory=_default_project_root)

    @property
    def knowledge_base_dir(self) -> Path:
        return self.project_root / "data" / "base_de_conhecimento"

    @property
    def index_dir(self) -> Path:
        return self.project_root / "data" / "index"

    @property
    def golden_set_path(self) -> Path:
        return self.project_root / "data" / "golden_set.json"

    @property
    def holdout_set_path(self) -> Path:
        """Casos inéditos, escritos depois do golden set e nunca usados para ajustar o prompt."""
        return self.project_root / "data" / "holdout_set.json"

    @property
    def reports_dir(self) -> Path:
        return self.project_root / "reports"

    @property
    def web_dir(self) -> Path:
        return self.project_root / "web"

    def resolve_provider(self) -> Literal["gemini", "openai"]:
        """Resolve o provedor ativo sem achismo: Gemini é padrão quando configurado."""
        if self.llm_provider == "gemini":
            if not self.gemini_api_key.strip():
                raise ConfigurationError(
                    "LLM_PROVIDER=gemini, mas GEMINI_API_KEY não está configurada no .env ou ambiente."
                )
            return "gemini"
        if self.llm_provider == "openai":
            if not self.openai_api_key.strip():
                raise ConfigurationError(
                    "LLM_PROVIDER=openai, mas OPENAI_API_KEY não está configurada no .env ou ambiente."
                )
            return "openai"

        if self.gemini_api_key.strip():
            return "gemini"
        if self.openai_api_key.strip():
            return "openai"

        raise ConfigurationError(
            "Nenhuma chave de API encontrada. Configure GEMINI_API_KEY (padrão) ou OPENAI_API_KEY no arquivo .env."
        )
