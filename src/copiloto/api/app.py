"""Aplicação FastAPI do Copiloto de Objeções com Fonte (P09)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from copiloto import __version__
from copiloto.config import ConfigurationError, Settings
from copiloto.domain.models import CopilotoResponse
from copiloto.ingestion.chunker import build_chunks
from copiloto.ingestion.parser import filter_vigente_documents, load_knowledge_base
from copiloto.pipeline.copilot_service import CopilotService
from copiloto.providers.errors import ProviderAPIError
from copiloto.providers.factory import build_providers
from copiloto.retrieval.hybrid_retriever import HybridIndexStore


class ConsultaRequest(BaseModel):
    objecao: str = Field(..., min_length=1, max_length=1500)
    top_k: int | None = Field(default=None, ge=1, le=10)


class AppRuntimeState:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.service: CopilotService | None = None
        self.store: HybridIndexStore | None = None
        self.startup_error: str | None = None

    def initialize(self) -> None:
        self.startup_error = None
        try:
            embedder, llm = build_providers(self.settings)
            try:
                store = HybridIndexStore.load(self.settings.index_dir, strategy="section")
                # Se o índice foi gerado com outro modelo de embedding, reindexa automaticamente
                if store.manifest.embedding_model != embedder.embedding_model:
                    store = self._reindex_internal(embedder)
            except FileNotFoundError:
                store = self._reindex_internal(embedder)

            self.store = store
            self.service = CopilotService(
                settings=self.settings,
                index_store=store,
                embedding_provider=embedder,
                llm_provider=llm,
            )
        except Exception as exc:
            self.startup_error = str(exc)
            self.service = None

    def _reindex_internal(self, embedder: Any) -> HybridIndexStore:
        docs = load_knowledge_base(self.settings.knowledge_base_dir)
        vigentes, descartados = filter_vigente_documents(docs)
        chunks = build_chunks(vigentes, strategy="section")
        return HybridIndexStore.build_and_save(
            chunks=chunks,
            discarded=descartados,
            total_files_read=len(docs),
            embedding_provider=embedder,
            index_dir=self.settings.index_dir,
            strategy="section",
        )

    def reindex(self) -> dict[str, Any]:
        embedder, llm = build_providers(self.settings)
        store = self._reindex_internal(embedder)
        self.store = store
        self.service = CopilotService(
            settings=self.settings,
            index_store=store,
            embedding_provider=embedder,
            llm_provider=llm,
        )
        self.startup_error = None
        return store.manifest.model_dump()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    runtime = AppRuntimeState(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        runtime.initialize()
        yield

    app = FastAPI(
        title="Copiloto de Objeções com Fonte — P09",
        version=__version__,
        description="RAG auditável sobre políticas vigentes da New Tech Intercâmbio (Green Belt Praxian AI).",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if cfg.web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(cfg.web_dir)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_frontend() -> FileResponse:
        index_html = cfg.web_dir / "index.html"
        if not index_html.exists():
            raise HTTPException(status_code=404, detail="Interface Web não encontrada em web/index.html.")
        return FileResponse(index_html)

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        manifest = runtime.store.manifest.model_dump() if runtime.store else None
        return {
            "status": "ok" if runtime.service is not None else "degraded",
            "version": __version__,
            "data_referencia": cfg.data_referencia,
            "provider": runtime.service.llm_provider.provider_name if runtime.service else None,
            "chat_model": runtime.service.llm_provider.chat_model if runtime.service else None,
            "embedding_model": runtime.service.embedding_provider.embedding_model if runtime.service else None,
            "startup_error": runtime.startup_error,
            "index": manifest,
        }

    @app.post("/api/v1/consultar", response_model=CopilotoResponse)
    def consultar_objecao(body: ConsultaRequest) -> CopilotoResponse:
        if runtime.service is None:
            runtime.initialize()
        if runtime.service is None:
            raise HTTPException(
                status_code=503,
                detail=runtime.startup_error or "Copiloto não inicializado. Verifique .env e chaves de API.",
            )
        try:
            return runtime.service.answer_objection(body.objecao, top_k=body.top_k)
        except (ConfigurationError, ProviderAPIError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/v1/reindex")
    def reindex() -> dict[str, Any]:
        try:
            manifest = runtime.reindex()
            return {"status": "reindexed", "index": manifest}
        except (ConfigurationError, ProviderAPIError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/v1/documentos")
    def listar_documentos() -> dict[str, Any]:
        docs = load_knowledge_base(cfg.knowledge_base_dir)
        vigentes, descartados = filter_vigente_documents(docs)
        section_chunks = build_chunks(vigentes, strategy="section")

        sections_by_doc: dict[str, list[str]] = {}
        for c in section_chunks:
            sections_by_doc.setdefault(c.doc_id, []).append(c.secao)

        return {
            "total_arquivos": len(docs),
            "vigentes": [
                {
                    "id": d.meta.id,
                    "titulo": d.meta.titulo,
                    "versao": d.meta.versao,
                    "vigente_desde": d.meta.vigente_desde,
                    "status": d.meta.status,
                    "area": d.meta.area,
                    "source_file": d.source_file,
                    "secoes": sections_by_doc.get(d.meta.id, []),
                }
                for d in vigentes
            ],
            "descartados": [d.model_dump() for d in descartados],
        }

    @app.get("/api/v1/objecoes-exemplo")
    def listar_objecoes_exemplo() -> dict[str, Any]:
        golden_file = cfg.golden_set_path
        if golden_file.exists():
            items = json.loads(golden_file.read_text(encoding="utf-8"))
            return {"source": "golden_set", "items": items}

        official_file = cfg.project_root / "data" / "objecoes_exemplo.json"
        if official_file.exists():
            items = json.loads(official_file.read_text(encoding="utf-8"))
            return {"source": "objecoes_exemplo", "items": items}
        return {"source": "none", "items": []}

    @app.get("/api/v1/golden-report")
    def obter_golden_report() -> dict[str, Any]:
        report_file = cfg.reports_dir / "golden_set_report.json"
        if not report_file.exists():
            return {"available": False, "message": "Execute `copiloto eval` para gerar o relatório."}
        data = json.loads(report_file.read_text(encoding="utf-8"))
        return {"available": True, **data}

    @app.get("/api/v1/benchmark")
    def obter_benchmark() -> dict[str, Any]:
        bench_file = cfg.reports_dir / "chunk_benchmark.json"
        if not bench_file.exists():
            return {"available": False, "message": "Execute `copiloto benchmark` para gerar o comparativo."}
        data = json.loads(bench_file.read_text(encoding="utf-8"))
        return {"available": True, **data}

    return app


app = create_app()
