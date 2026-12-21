import json
from scripts.evaluate_dataset import DATASET_PATH, measure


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
