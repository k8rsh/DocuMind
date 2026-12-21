import json
import sys
import pytest
from scripts.evaluate_dataset import DATASET_PATH, aggregate, measure, summarize_latency


def test_benchmark_labels_reference_existing_passages_and_expected_citations():
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    passage_ids = {passage["id"] for passage in dataset["passages"]}
    assert len(passage_ids) == len(dataset["passages"])
    assert len(dataset["passages"]) >= 40
    assert len(dataset["queries"]) >= 40
    assert {query["case_type"] for query in dataset["queries"]} >= {
        "paraphrase", "hard_negative", "multi_document", "ambiguous", "incomplete", "contradictory", "out_of_scope"
    }
    for query in dataset["queries"]:
        assert set(query["relevant_passage_ids"]) <= passage_ids
        assert set(query["expected_citations"]) <= set(query["relevant_passage_ids"])


def test_metrics_handle_multiple_relevant_passages():
    metrics = measure(["A", "noise", "B"], ["A", "B"])
    assert metrics["recall@1"] == 0.5
    assert metrics["recall@3"] == 1.0
    assert metrics["precision@3"] == 2 / 3
    assert metrics["mrr@10"] == 1.0


def test_latency_summary_uses_nearest_rank_p95():
    assert summarize_latency([4.0, 1.0, 3.0, 2.0]) == {"count": 4, "median_ms": 2.5, "p95_ms": 4.0}
    assert summarize_latency([]) == {}


def test_lexical_evaluation_reports_only_bm25_with_reproducibility_metadata(tmp_path, monkeypatch):
    from scripts import evaluate_dataset

    output = tmp_path / "lexical-results.json"
    monkeypatch.setattr(sys, "argv", ["evaluate_dataset", "--lexical-only", "--output", str(output)])
    assert evaluate_dataset.main() == 0

    result = json.loads(output.read_text(encoding="utf-8"))
    assert set(result["macro_metrics_answerable"]) == {"bm25"}
    assert result["run_provenance"]["mode"] == "lexical-only"
    assert len(result["run_provenance"]["dataset_sha256"]) == 64
    assert len(result["run_provenance"]["requirements_lock_sha256"]) == 64
    assert result["run_provenance"]["reranker_provider"] == "disabled-by-lexical-only"
    assert result["run_provenance"]["embedding_provider"] == "disabled-by-lexical-only"
    assert result["latency_ms_per_query"]["bm25"]["count"] == result["query_count"]
    assert result["resource_metrics"]["peak_traced_python_bytes"] > 0
    assert "native model" in result["resource_metrics"]["note"]
    assert all("bm25" in query["latency_ms_by_method"] for query in result["queries"])


def test_measured_local_full_model_artifact_has_complete_provenance_and_cross_encoder_results():
    result_path = DATASET_PATH.with_name("results-full-local.json")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    expected_methods = {"bm25", "dense", "hybrid_rrf", "hybrid_cross_encoder"}

    assert result["run_provenance"]["mode"] == "configured-providers"
    assert result["run_provenance"]["embedding_model"] == "fastembed:BAAI/bge-small-en-v1.5"
    assert result["reranker_model"] == "Xenova/ms-marco-MiniLM-L-6-v2"
    assert result["reranker_modes"] == {"cross-encoder": result["query_count"]}
    assert set(result["macro_metrics_answerable"]) == expected_methods
    assert result["passage_count"] == 45
    assert result["query_count"] == 50
    for query in result["queries"]:
        assert set(query["ranked_passage_ids"]) == expected_methods
        assert set(query["latency_ms_by_method"]) == expected_methods

    for method in expected_methods:
        per_query = [
            query["metrics_against_supporting_passages"][method]
            for query in result["queries"] if query["answerable"]
        ]
        assert result["macro_metrics_answerable"][method] == aggregate(per_query)
        assert result["latency_ms_per_query"][method]["count"] == result["query_count"]


def test_explicit_reranker_failure_stops_full_benchmark_instead_of_claiming_fallback(tmp_path, monkeypatch):
    from scripts import evaluate_dataset
    from documind.config import settings
    from documind.services.reranking import RerankerProviderError

    output = tmp_path / "must-not-report-cross-encoder.json"
    monkeypatch.setattr(sys, "argv", ["evaluate_dataset", "--output", str(output)])
    monkeypatch.setattr(evaluate_dataset, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(evaluate_dataset, 'selected_embedding_model', lambda: 'mock-test-model')
    monkeypatch.setattr(settings, "reranker_provider", "fastembed")

    def fail_reranking(*_args, **_kwargs):
        raise RerankerProviderError("explicit reranker failed")

    monkeypatch.setattr(evaluate_dataset, "rerank", fail_reranking)
    with pytest.raises(RerankerProviderError, match="explicit reranker failed"):
        evaluate_dataset.main()
    assert not output.exists()


def test_automatic_reranker_fallback_does_not_create_cross_encoder_metrics(tmp_path, monkeypatch):
    from scripts import evaluate_dataset
    from documind.config import settings

    output = tmp_path / "must-not-report-fallback-as-cross-encoder.json"
    monkeypatch.setattr(sys, "argv", ["evaluate_dataset", "--output", str(output)])
    monkeypatch.setattr(evaluate_dataset, "embed_texts", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(evaluate_dataset, 'selected_embedding_model', lambda: 'mock-test-model')
    monkeypatch.setattr(settings, "reranker_provider", "auto")
    monkeypatch.setattr(
        evaluate_dataset,
        "rerank",
        lambda _question, candidates: (candidates, "rrf-fallback"),
    )

    with pytest.raises(RuntimeError, match="requires a cross-encoder result"):
        evaluate_dataset.main()
    assert not output.exists()
