"""Índice híbrido ultrarrápido (Vetorial L2-normalizado + BM25 PT-BR + RRF).

Mantém embeddings em `float32` (.npy) e chunks/manifesto em JSON no disco, carregando
em memória em milissegundos e garantindo `status == "vigente"` em dupla camada.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from copiloto.domain.models import (
    Chunk,
    ChunkStrategy,
    DiscardedDocument,
    IndexManifest,
    TrechoRecuperado,
)
from copiloto.domain.ports import EmbeddingProvider

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Stopwords PT-BR cuidadosamente escolhidas preservando negações ("nao", "sem") e termos de domínio
_PT_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "as", "o", "os", "um", "uma", "uns", "umas",
        "de", "do", "da", "dos", "das", "em", "no", "na", "nos", "nas",
        "por", "para", "pra", "com", "sobre", "entre", "ate", "apos",
        "e", "ou", "mas", "que", "se", "como", "quando", "onde", "qual", "quais",
        "eu", "me", "meu", "minha", "meus", "minhas", "voce", "voces", "seu", "sua",
        "ele", "ela", "eles", "elas", "nosso", "nossa", "este", "esta", "esse", "essa",
        "isso", "isto", "estao", "ser", "sou", "sao", "foi", "vai", "vou", "tem", "ter",
        "ja", "muito", "mais", "tambem", "so", "aqui", "la", "ai", "ao", "aos",
        "pelo", "pela", "pelos", "pelas", "antes", "depois", "agora", "ainda", "mesmo",
        "tudo", "nada", "algum", "alguma", "fora", "posso", "pode", "podem", "vezes",
        "ficar", "dar", "fazer", "saber", "quero", "tenho", "preciso", "precisa",
        "acham", "acho", "vale", "pena", "conseguir", "der", "ir",
    }
)


def tokenize_pt(text: str) -> list[str]:
    """Tokeniza texto em português evitando colisões homógrafas (ex.: 'pais' vs 'país')."""
    lower = text.lower()
    # Preserva distinção entre "país" (nação) e "pais" (genitores) antes do accent folding
    lower = re.sub(r"\bpaís\b", "pais_nacao", lower)
    lower = re.sub(r"\bpaíses\b", "paises_nacoes", lower)
    normalized = unicodedata.normalize("NFKD", lower)
    ascii_text = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    tokens = _TOKEN_RE.findall(ascii_text)
    filtered = [tok for tok in tokens if len(tok) > 1 and tok not in _PT_STOPWORDS]
    return filtered or tokens


def _l2_normalize(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    return (matrix / norms).astype(np.float32)


@dataclass(slots=True)
class RetrievalHit:
    """Resultado interno unindo o Chunk literal completo e suas pontuações de busca."""

    chunk: Chunk
    score: float
    semantic_score: float
    bm25_score: float
    rrf_score: float

    def to_trecho_recuperado(self) -> TrechoRecuperado:
        cleaned = re.sub(r"\*\*|__", "", self.chunk.content)
        cleaned = re.sub(r"(?m)^\s*\|[-:\s|]+\|\s*$", " ", cleaned)
        cleaned = re.sub(r"\s*\|\s*", " · ", cleaned)
        preview = " ".join(cleaned.split())
        if len(preview) > 220:
            preview = preview[:217].rstrip() + "..."
        return TrechoRecuperado(
            id=self.chunk.doc_id,
            secao=self.chunk.secao,
            score=round(self.score, 4),
            titulo=self.chunk.titulo,
            area=self.chunk.area,
            semantic_score=round(self.semantic_score, 4),
            bm25_score=round(self.bm25_score, 4),
            rrf_score=round(self.rrf_score, 6),
            trecho_preview=preview,
        )


class HybridIndexStore:
    """Armazenamento híbrido em disco/memória para busca semântica + lexical."""

    def __init__(
        self,
        manifest: IndexManifest,
        chunks: list[Chunk],
        embeddings: np.ndarray,
    ) -> None:
        if len(chunks) != embeddings.shape[0]:
            raise ValueError("Número de chunks diverge da matriz de embeddings.")
        for chunk in chunks:
            if chunk.status != "vigente":
                raise ValueError(f"Índice corrompido: chunk não vigente '{chunk.chunk_id}'.")

        self.manifest = manifest
        self.chunks = chunks
        self.embeddings = _l2_normalize(embeddings.astype(np.float32))
        self._tokenized_corpus = [tokenize_pt(c.embedding_text) for c in chunks]
        self._bm25 = BM25Okapi(self._tokenized_corpus)
        self._query_vec_cache: dict[str, np.ndarray] = {}

    @classmethod
    def build_and_save(
        cls,
        chunks: list[Chunk],
        discarded: list[DiscardedDocument],
        total_files_read: int,
        embedding_provider: EmbeddingProvider,
        index_dir: Path,
        strategy: ChunkStrategy = "section",
    ) -> HybridIndexStore:
        """Gera embeddings para os chunks vigentes, salva o índice e retorna o store pronto."""
        if not chunks:
            raise ValueError("Nenhum chunk vigente disponível para indexação.")

        texts = [c.embedding_text for c in chunks]
        vectors = embedding_provider.embed_texts(texts, task_type="document")
        matrix = _l2_normalize(np.asarray(vectors, dtype=np.float32))

        vigente_ids = sorted({c.doc_id for c in chunks})
        manifest = IndexManifest(
            created_at_iso=datetime.now(UTC).isoformat(),
            provider=embedding_provider.provider_name,
            embedding_model=embedding_provider.embedding_model,
            chunk_strategy=strategy,
            total_arquivos_lidos=total_files_read,
            total_documentos_vigentes=len(vigente_ids),
            total_chunks=len(chunks),
            documentos_vigentes_ids=vigente_ids,
            documentos_descartados=discarded,
        )

        store = cls(manifest=manifest, chunks=chunks, embeddings=matrix)
        store.save(index_dir)
        return store

    @staticmethod
    def _artifact_paths(index_dir: Path, strategy: ChunkStrategy) -> tuple[Path, Path, Path]:
        prefix = f"vigente_{strategy}"
        return (
            index_dir / f"{prefix}_manifest.json",
            index_dir / f"{prefix}_chunks.json",
            index_dir / f"{prefix}_embeddings.npy",
        )

    def save(self, index_dir: Path) -> None:
        index_dir.mkdir(parents=True, exist_ok=True)
        manifest_path, chunks_path, emb_path = self._artifact_paths(
            index_dir, self.manifest.chunk_strategy
        )
        manifest_path.write_text(
            self.manifest.model_dump_json(indent=2),
            encoding="utf-8",
        )
        chunks_payload = [c.model_dump() for c in self.chunks]
        chunks_path.write_text(
            json.dumps(chunks_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        np.save(emb_path, self.embeddings)

    @classmethod
    def load(cls, index_dir: Path, strategy: ChunkStrategy = "section") -> HybridIndexStore:
        manifest_path, chunks_path, emb_path = cls._artifact_paths(index_dir, strategy)
        if not (manifest_path.exists() and chunks_path.exists() and emb_path.exists()):
            raise FileNotFoundError(
                f"Índice '{strategy}' não encontrado em {index_dir}. Execute `copiloto index` primeiro."
            )

        manifest = IndexManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
        raw_chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        chunks = [Chunk.model_validate(item) for item in raw_chunks]
        embeddings = np.load(emb_path)
        return cls(manifest=manifest, chunks=chunks, embeddings=embeddings)

    def _get_query_vector(
        self,
        query: str,
        embedding_provider: EmbeddingProvider,
    ) -> np.ndarray:
        cache_key = f"{embedding_provider.provider_name}:{embedding_provider.embedding_model}:{query}"
        cached = self._query_vec_cache.get(cache_key)
        if cached is not None:
            return cached

        raw_vec = embedding_provider.embed_texts([query], task_type="query")[0]
        arr = np.asarray(raw_vec, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        vec = arr / norm if norm > 0.0 else arr
        if len(self._query_vec_cache) > 256:
            self._query_vec_cache.clear()
        self._query_vec_cache[cache_key] = vec
        return vec

    def search(
        self,
        query: str,
        embedding_provider: EmbeddingProvider,
        top_k: int = 5,
        rrf_k: int = 60,
        dense_weight: float = 0.65,
        bm25_weight: float = 0.35,
    ) -> list[RetrievalHit]:
        """Executa busca híbrida (Vetorial + BM25 via RRF) estritamente em chunks vigentes."""
        if not query.strip():
            return []

        query_vec = self._get_query_vector(query, embedding_provider)
        semantic_scores = self.embeddings @ query_vec

        query_tokens = tokenize_pt(query)
        bm25_scores = (
            np.asarray(self._bm25.get_scores(query_tokens), dtype=np.float32)
            if query_tokens
            else np.zeros(len(self.chunks), dtype=np.float32)
        )

        # Ranking denso (1-indexed)
        dense_order = np.argsort(-semantic_scores)
        dense_rank = np.empty(len(self.chunks), dtype=np.int32)
        dense_rank[dense_order] = np.arange(1, len(self.chunks) + 1)

        # Ranking lexical (somente contribui quando bm25 > 0 para evitar ruído em queries sem sobreposição)
        bm25_order = np.argsort(-bm25_scores)
        bm25_rank = np.empty(len(self.chunks), dtype=np.int32)
        bm25_rank[bm25_order] = np.arange(1, len(self.chunks) + 1)

        max_bm25 = float(np.max(bm25_scores)) if len(bm25_scores) else 0.0

        hits: list[RetrievalHit] = []
        for idx, chunk in enumerate(self.chunks):
            # Defesa em profundidade: garante em tempo de consulta que apenas vigentes saem
            if chunk.status != "vigente":
                continue

            sem = float(np.clip(semantic_scores[idx], 0.0, 1.0))
            bm25_val = float(bm25_scores[idx])
            bm25_norm = (bm25_val / max_bm25) if max_bm25 > 0.0 else 0.0

            rrf = dense_weight / (rrf_k + int(dense_rank[idx]))
            if bm25_val > 0.0 and sem >= 0.28:
                rrf += bm25_weight / (rrf_k + int(bm25_rank[idx]))

            # Fusão híbrida calibrada: semântica governa o ranking; BM25 só reforça chunks semanticamente pertinentes
            lexical_boost = (0.15 * bm25_norm) if (bm25_val > 0.0 and sem >= 0.28) else 0.0
            combined_score = float(np.clip(0.85 * sem + lexical_boost, 0.0, 1.0))

            hits.append(
                RetrievalHit(
                    chunk=chunk,
                    score=combined_score,
                    semantic_score=sem,
                    bm25_score=bm25_val,
                    rrf_score=rrf,
                )
            )

        hits.sort(key=lambda h: (h.score, h.semantic_score, h.rrf_score), reverse=True)
        return hits[:top_k]
