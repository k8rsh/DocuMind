import math
import re
from collections import Counter
import logging
from sqlalchemy.orm import Session
from documind.models import Chunk, Document
from documind.services.embeddings import embed_query, selected_embedding_model
from documind.config import settings
from documind.services.reranking import rerank

TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
STOP_WORDS = {"a", "an", "and", "are", "as", "at", "be", "been", "by", "can", "does", "for", "from", "has", "have", "how", "in", "into", "is", "it", "its", "of", "on", "or", "should", "that", "the", "their", "this", "to", "was", "were", "what", "when", "where", "which", "who", "why", "with"}
logger = logging.getLogger(__name__)

def tokens(text: str) -> list[str]:
    return [token for token in (t.lower() for t in TOKEN_RE.findall(text)) if token not in STOP_WORDS]

def lexical_scores(query: str, rows: list[Chunk]) -> list[tuple[Chunk, float]]:
    q = tokens(query)
    if not q or not rows:
        return []
    docs = [tokens(row.content) for row in rows]
    avgdl = sum(map(len, docs)) / max(len(docs), 1)
    df = Counter(t for doc in docs for t in set(doc))
    n = len(docs)
    scored = []
    for row, doc in zip(rows, docs):
        counts = Counter(doc)
        score = 0.0
        for term in set(q):
            if not counts[term]:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            tf = counts[term]
            denom = tf + 1.5 * (1 - 0.75 + 0.75 * len(doc) / max(avgdl, 1))
            score += idf * (tf * 2.5) / denom
        if score:
            scored.append((row, score))
    return sorted(scored, key=lambda x: x[1], reverse=True)

def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x*y for x, y in zip(a, b))
    na = math.sqrt(sum(x*x for x in a))
    nb = math.sqrt(sum(y*y for y in b))
    return dot / (na * nb) if na and nb else 0.0

def reciprocal_rank_fusion(*rankings: list[tuple[Chunk, float]], rrf_k: int = 60) -> list[tuple[Chunk, float]]:
    """Fuse ranked lists using reciprocal rank; scores are for ordering only."""
    fused: dict[int, float] = {}
    objects: dict[int, Chunk] = {}
    for ranking in rankings:
        for rank, (row, _score) in enumerate(ranking, start=1):
            fused[row.id] = fused.get(row.id, 0.0) + 1.0 / (rrf_k + rank)
            objects[row.id] = row
    ordered = sorted(fused, key=lambda cid: (fused[cid], -cid), reverse=True)
    return [(objects[cid], fused[cid]) for cid in ordered]

def retrieve(db: Session, question: str, top_k: int, document_ids: list[int] | None = None):
    query = db.query(Chunk).join(Document)
    if document_ids:
        query = query.filter(Chunk.document_id.in_(document_ids))
    rows = query.all()
    if not rows:
        return []
    lexical = lexical_scores(question, rows)
    vector = embed_query(question)
    dense = []
    model_id = selected_embedding_model()
    if vector and model_id:
        dense = sorted(
            [(row, score) for row in rows
             if isinstance(row.embedding, dict) and row.embedding.get("model") == model_id
             for score in [cosine(vector, row.embedding.get("vector", []))]
             if score > 0],
            key=lambda x: x[1], reverse=True
        )
    # Reciprocal Rank Fusion combines BM25 and dense rankings. A local
    # cross-encoder reranks the bounded candidate pool when configured.
    fused = reciprocal_rank_fusion(lexical, dense)
    if not fused:
        return []
    candidates = fused[:settings.rerank_candidate_pool]
    try:
        reranked, mode = rerank(question, candidates)
    except Exception:
        if settings.reranker_provider == "fastembed":
            raise
        logger.exception("Optional reranking failed; preserving RRF order")
        reranked, mode = candidates, "rrf-fallback"
    logger.info("Retrieved %d candidates using %s", len(reranked), mode)
    return reranked[:top_k]
