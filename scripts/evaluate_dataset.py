"""Compare BM25, dense, RRF, and RRF plus cross-encoder on shared qrels."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
from statistics import median
import sys
import time
import tracemalloc
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from documind.config import settings
from documind.services.embeddings import embed_texts, selected_embedding_model
from documind.services.reranking import rerank
from documind.services.retrieval import cosine, lexical_scores, reciprocal_rank_fusion

DATASET_PATH = ROOT / "evaluation" / "benchmark.json"
RESULTS_PATH = ROOT / "evaluation" / "results.json"


def dcg(ranked_ids: list[str], relevant: set[str], k: int) -> float:
    return sum(1 / math.log2(rank + 1) for rank, pid in enumerate(ranked_ids[:k], 1) if pid in relevant)


def measure(ranked_ids: list[str], relevant_ids: list[str], k_values=(1, 3, 5, 10)) -> dict:
    relevant = set(relevant_ids)
    values = {}
    for k in k_values:
        hits = sum(pid in relevant for pid in ranked_ids[:k])
        values[f"recall@{k}"] = hits / len(relevant) if relevant else 0.0
        values[f"precision@{k}"] = hits / k
        ideal_count = min(len(relevant), k)
        ideal = sum(1 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
        values[f"ndcg@{k}"] = dcg(ranked_ids, relevant, k) / ideal if ideal else 0.0
    first = next((rank for rank, pid in enumerate(ranked_ids[:10], 1) if pid in relevant), None)
    values["mrr@10"] = 1 / first if first else 0.0
    return values


def aggregate(records: list[dict]) -> dict:
    if not records:
        return {}
    return {key: round(sum(row[key] for row in records) / len(records), 4) for key in records[0]}


def summarize_latency(samples_ms: list[float]) -> dict:
    """Summarize observed per-query wall time using nearest-rank percentiles."""
    ordered = sorted(samples_ms)
    if not ordered:
        return {}
    return {
        "count": len(ordered),
        "median_ms": round(median(ordered), 3),
        "p95_ms": round(ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)], 3),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RESULTS_PATH)
    parser.add_argument("--lexical-only", action="store_true", help="skip embedding and report only BM25/RRF lexical results")
    args = parser.parse_args()
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    rows = [SimpleNamespace(id=i + 1, dataset_id=p["id"], document_id=p["filename"], filename=p["filename"], page_number=p["page_number"], content=p["text"], embedding=None) for i, p in enumerate(dataset["passages"])]
    vector_by_id: dict[int, list[float]] = {}
    model_id = None
    query_vectors: list[list[float] | None] = [None] * len(dataset["queries"])
    if not args.lexical_only:
        vectors = embed_texts([row.content for row in rows])
        model_id = selected_embedding_model()
        if not vectors or not model_id:
            raise RuntimeError("Dense comparison needs a configured embedding provider and available model weights; use --lexical-only for the lexical baseline")
        vector_by_id = {row.id: vector for row, vector in zip(rows, vectors)}
        embedded_queries = embed_texts([item["question"] for item in dataset["queries"]])
        if not embedded_queries:
            raise RuntimeError("Embedding provider returned no vectors for benchmark questions")
        query_vectors = list(embedded_queries)

    tracemalloc.start()
    method_names = ("bm25",) if args.lexical_only else ("bm25", "dense", "hybrid_rrf", "hybrid_cross_encoder")
    method_records: dict[str, list[dict]] = {name: [] for name in method_names}
    case_records: dict[str, dict[str, list[dict]]] = {}
    details = []
    latency_records: dict[str, list[float]] = {name: [] for name in method_names}
    rerank_modes: dict[str, int] = {}
    for item, query_vector in zip(dataset["queries"], query_vectors):
        question = item["question"]
        stage_start = time.perf_counter()
        lexical = lexical_scores(question, rows)
        bm25_ms = (time.perf_counter() - stage_start) * 1000
        dense: list[tuple[object, float]] = []
        dense_start = time.perf_counter()
        if query_vector:
            for row in rows:
                score = cosine(query_vector, vector_by_id[row.id])
                if score > 0:
                    dense.append((row, score))
            dense.sort(key=lambda pair: pair[1], reverse=True)
        dense_ms = (time.perf_counter() - dense_start) * 1000 if query_vector else 0.0
        fusion_start = time.perf_counter()
        fused = reciprocal_rank_fusion(lexical, dense)
        fusion_ms = (time.perf_counter() - fusion_start) * 1000
        rerank_ms = 0.0
        if args.lexical_only:
            reranked, mode = fused[:settings.rerank_candidate_pool], "lexical-only"
        else:
            rerank_start = time.perf_counter()
            try:
                reranked, mode = rerank(question, fused[:settings.rerank_candidate_pool])
            except Exception:
                if settings.reranker_provider == "fastembed":
                    raise
                reranked, mode = fused[:settings.rerank_candidate_pool], "rrf-fallback"
            rerank_ms = (time.perf_counter() - rerank_start) * 1000
        if not args.lexical_only and mode != "cross-encoder":
            raise RuntimeError(
                "Full benchmark comparison requires a cross-encoder result for every query; "
                f"query {item['id']} used reranker mode {mode!r}. Configure a working "
                "RERANKER_PROVIDER=fastembed, or use --lexical-only for the offline BM25 baseline."
            )
        rerank_modes[mode] = rerank_modes.get(mode, 0) + 1
        # Match production's bounded cross-encoder pool, keeping remaining RRF rows.
        cross = reranked + fused[settings.rerank_candidate_pool:]
        rankings = {
            "bm25": [row.dataset_id for row, _ in lexical],
            "dense": [row.dataset_id for row, _ in dense],
            "hybrid_rrf": [row.dataset_id for row, _ in fused],
            "hybrid_cross_encoder": [row.dataset_id for row, _ in cross],
        }
        relevant = item["relevant_passage_ids"]
        per_method = {name: measure(rankings[name], relevant) for name in method_names}
        latency_by_method = {"bm25": bm25_ms}
        if not args.lexical_only:
            latency_by_method.update({
                "dense": dense_ms,
                "hybrid_rrf": bm25_ms + dense_ms + fusion_ms,
                "hybrid_cross_encoder": bm25_ms + dense_ms + fusion_ms + rerank_ms,
            })
        for name, elapsed_ms in latency_by_method.items():
            latency_records[name].append(elapsed_ms)
        case_records.setdefault(item["case_type"], {name: [] for name in method_records})
        for name in method_records:
            case_records[item["case_type"]][name].append(per_method[name])
        if item["answerable"]:
            for name in method_records:
                method_records[name].append(per_method[name])
        details.append({
            "id": item["id"], "question": question, "answerable": item["answerable"], "case_type": item["case_type"],
            "relevant_passage_ids": relevant, "expected_citations": item["expected_citations"],
            "ranked_passage_ids": {name: rankings[name] for name in method_names},
            "metrics_against_supporting_passages": per_method,
            "latency_ms_by_method": {name: round(value, 3) for name, value in latency_by_method.items()},
            "cross_encoder_scores": {row.dataset_id: round(score, 6) for row, score in reranked} if mode == "cross-encoder" else {},
        })

    _current_bytes, peak_traced_python_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    result = {
        "run_provenance": {
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "lexical-only" if args.lexical_only else "configured-providers",
            "python_version": platform.python_version(),
            "platform": sys.platform,
            "dataset_sha256": sha256_file(DATASET_PATH),
            "requirements_lock_sha256": sha256_file(ROOT / "requirements-lock.txt"),
            "embedding_provider": "disabled-by-lexical-only" if args.lexical_only else settings.embedding_provider,
            "embedding_model": model_id,
            "reranker_provider": "disabled-by-lexical-only" if args.lexical_only else settings.reranker_provider,
        },
        "dataset_version": dataset["version"], "passage_count": len(rows), "query_count": len(details),
        "answerable_query_count": sum(q["answerable"] for q in dataset["queries"]),
        "unanswerable_query_count": sum(not q["answerable"] for q in dataset["queries"]),
        "case_types": sorted({q["case_type"] for q in dataset["queries"]}),
        "embedding_model": model_id, "reranker_model": settings.reranker_model,
        "reranker_modes": rerank_modes,
        "latency_ms_per_query": {name: summarize_latency(samples) for name, samples in latency_records.items()},
        "resource_metrics": {
            "peak_traced_python_bytes": peak_traced_python_bytes,
            "note": "Tracing starts after embedding setup and measures query-ranking Python allocations only; native model, memory-mapped, and GPU allocations are excluded.",
        },
        "latency_scope": "Per-query ranking stages; excludes batched embedding generation, model initialization/download, disk I/O, and process startup. Timings are single-run observations, not a performance guarantee.",
        "answerability_score_review": {},
        "macro_metrics_answerable": {name: aggregate(values) for name, values in method_records.items() if values},
        "macro_metrics_by_case_type": {case_type: {name: aggregate(values) for name, values in methods.items() if values} for case_type, methods in case_records.items()},
        "unanswerable_retrieval": {
            "queries_with_supporting_passage_labels": sum(bool(q["relevant_passage_ids"]) for q in dataset["queries"] if not q["answerable"]),
            "queries_without_supporting_passage_labels": sum(not q["relevant_passage_ids"] for q in dataset["queries"] if not q["answerable"]),
            "note": "Retrieving a labeled passage does not make an incomplete, ambiguous, contradictory, or out-of-scope question answerable.",
        },
        "queries": details,
        "limitations": [
            "All documents and questions are fictional and manually authored; labels are not independently adjudicated.",
            "A single small corpus cannot represent real PDFs, chunk boundaries, OCR errors, or production query distributions.",
            "Metrics measure retrieval of labeled supporting passages, not answer correctness or abstention quality.",
            "The exact local models and configured reranker are recorded; results are not claims about other providers or models.",
        ],
    }
    scored = [
        (query["answerable"], max(query["cross_encoder_scores"].values()))
        for query in details if query["cross_encoder_scores"]
    ]
    yes_scores = [score for answerable, score in scored if answerable]
    no_scores = [score for answerable, score in scored if not answerable]
    if yes_scores and no_scores:
        result["answerability_score_review"] = {
            "score": "maximum raw cross-encoder score in the production RRF candidate pool",
            "minimum_answerable_score": round(min(yes_scores), 6),
            "maximum_non_answerable_score": round(max(no_scores), 6),
            "single_threshold_separates_all_labels": max(no_scores) < min(yes_scores),
            "threshold_used_in_application": None,
            "decision": "Do not gate answerability with one global cross-encoder cutoff; score ranges overlap on these labels.",
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Dataset: {len(rows)} passages, {len(details)} queries; dense model={model_id or 'disabled'}; reranker modes={rerank_modes}")
    print("Method                 R@1    R@5    P@5    MRR@10   nDCG@5   median ms  p95 ms")
    for name, metrics in result["macro_metrics_answerable"].items():
        latency = result["latency_ms_per_query"][name]
        print(f"{name:<22} {metrics['recall@1']:.3f}  {metrics['recall@5']:.3f}  {metrics['precision@5']:.3f}  {metrics['mrr@10']:.3f}    {metrics['ndcg@5']:.3f}   {latency['median_ms']:>8.3f}  {latency['p95_ms']:>7.3f}")
    print(f"Peak traced Python allocation: {peak_traced_python_bytes:,} bytes (native model allocations excluded)")
    print(f"Detailed per-query output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
