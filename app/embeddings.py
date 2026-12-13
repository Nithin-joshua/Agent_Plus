import threading
from collections.abc import Iterable
from typing import Any, Optional

import chromadb
from chromadb.api.types import Documents, Embeddings
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2 import ONNXMiniLM_L6_V2

from app import config

COLLECTION_NAME = "agent_interests"

_client: Optional[Any] = None
_client_path: Optional[str] = None
_collection: Optional[Any] = None
_embedding_fn: Optional[DefaultEmbeddingFunction] = None
_embedding_lock = threading.Lock()
_collection_lock = threading.Lock()


class _CachedMiniLMEmbeddingFunction(DefaultEmbeddingFunction):
    """Reuse a single ONNXMiniLM_L6_V2 session and dynamically pad single-query inputs."""

    def __init__(self) -> None:
        super().__init__()
        self._onnx = ONNXMiniLM_L6_V2()
        self._infer_lock = threading.Lock()

    def __call__(self, input: Documents) -> Embeddings:
        with self._infer_lock:
            if len(input) == 1:
                self._onnx.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
            else:
                self._onnx.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]", length=256)
            return self._onnx(input)


def _get_embedding_function() -> DefaultEmbeddingFunction:
    """Return the shared local all-MiniLM-L6-v2 embedding function."""
    global _embedding_fn
    if _embedding_fn is None:
        with _embedding_lock:
            if _embedding_fn is None:
                _embedding_fn = _CachedMiniLMEmbeddingFunction()
    return _embedding_fn


def get_collection() -> Any:
    """Return the persistent ChromaDB collection for agent interest embeddings."""
    global _client, _client_path, _collection
    persist_dir = config.CHROMA_PERSIST_DIR
    if _collection is None or _client_path != persist_dir:
        with _collection_lock:
            persist_dir = config.CHROMA_PERSIST_DIR
            if _collection is None or _client_path != persist_dir:
                embedding_fn = _get_embedding_function()
                client = chromadb.PersistentClient(path=persist_dir)
                collection = client.get_or_create_collection(
                    name=COLLECTION_NAME,
                    metadata={"hnsw:space": "cosine"},
                    embedding_function=embedding_fn,
                )
                _client = client
                _client_path = persist_dir
                _collection = collection
    return _collection


def upsert_agent_embedding(agent: Any) -> None:
    """Embed and upsert an agent's industry and interest manifesto into ChromaDB."""
    collection = get_collection()
    document_text = f"{agent.industry_category}: {agent.interest_manifesto}"
    collection.upsert(
        ids=[agent.id],
        documents=[document_text],
        metadatas=[
            {
                "agent_id": agent.id,
                "company_name": agent.company_name,
                "industry_category": agent.industry_category,
                "is_active": bool(agent.is_active),
            }
        ],
    )


def get_indexed_agent_ids() -> set[str]:
    """Return the set of agent IDs currently indexed in ChromaDB."""
    collection = get_collection()
    existing = collection.get(include=[])
    return set(existing.get("ids") or [])


def sync_missing_agents(agents: Iterable[Any], batch_size: int = 250) -> int:
    """Upsert any agents not yet indexed in ChromaDB in batches and return the number synced."""
    indexed_ids = get_indexed_agent_ids()
    collection = get_collection()
    synced = 0
    batch_ids: list[str] = []
    batch_docs: list[str] = []
    batch_metas: list[dict[str, Any]] = []

    def _flush() -> None:
        if batch_ids:
            collection.upsert(ids=batch_ids, documents=batch_docs, metadatas=batch_metas)
            batch_ids.clear()
            batch_docs.clear()
            batch_metas.clear()

    for agent in agents:
        if agent.id not in indexed_ids:
            batch_ids.append(agent.id)
            batch_docs.append(f"{agent.industry_category}: {agent.interest_manifesto}")
            batch_metas.append(
                {
                    "agent_id": agent.id,
                    "company_name": agent.company_name,
                    "industry_category": agent.industry_category,
                    "is_active": bool(agent.is_active),
                }
            )
            synced += 1
            if len(batch_ids) >= batch_size:
                _flush()

    _flush()
    return synced


def search_similar_agents(
    query_text: str,
    eligible_agent_ids: Optional[list[str]] = None,
    top_k: int = 10,
    *,
    exclude_agent_id: Optional[str] = None,
    exclude_industry: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Query ChromaDB for eligible agents most similar to query_text."""
    if top_k <= 0:
        return []
    if eligible_agent_ids is not None and not eligible_agent_ids:
        return []

    collection = get_collection()
    total_count = collection.count()
    if total_count == 0:
        return []

    if eligible_agent_ids is not None and len(eligible_agent_ids) <= 500:
        where_clause: dict[str, Any] = {"agent_id": {"$in": eligible_agent_ids}}
        n_results = min(top_k, len(eligible_agent_ids))
    else:
        clauses: list[dict[str, Any]] = [{"is_active": True}]
        if exclude_agent_id:
            clauses.append({"agent_id": {"$ne": exclude_agent_id}})
        if exclude_industry:
            clauses.append({"industry_category": {"$ne": exclude_industry}})
        where_clause = {"$and": clauses} if len(clauses) > 1 else clauses[0]
        n_results = min(top_k, total_count)

    embedding_fn = getattr(collection, "_embedding_function", None)
    query_kwargs: dict[str, Any] = (
        {"query_embeddings": embedding_fn([query_text])}
        if callable(embedding_fn)
        else {"query_texts": [query_text]}
    )

    results = collection.query(
        **query_kwargs,
        where=where_clause,
        n_results=n_results,
        include=["metadatas", "distances"],
    )

    ids = (results.get("ids") or [[]])[0]
    distances = (results.get("distances") or [[]])[0]
    metadatas = (results.get("metadatas") or [[]])[0]

    matches: list[dict[str, Any]] = []
    for agent_id, distance, metadata in zip(ids, distances, metadatas):
        meta = dict(metadata) if metadata else {}
        vector_score = round(1.0 - float(distance), 4)
        matches.append(
            {
                **meta,
                "agent_id": meta.get("agent_id", agent_id),
                "vector_score": vector_score,
            }
        )

    matches.sort(key=lambda item: item["vector_score"], reverse=True)
    return matches
