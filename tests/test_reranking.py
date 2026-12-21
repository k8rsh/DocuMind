from types import SimpleNamespace

import pytest

from documind.config import settings
from documind.services import reranking


def test_cross_encoder_changes_order_and_only_scores_bounded_pool(monkeypatch):
    class FakeCrossEncoder:
        def __init__(self, model_name):
            assert model_name == settings.reranker_model

        def rerank(self, query, documents):
            assert query == "leave entitlement"
            assert documents == ["unrelated", "relevant"]
            return [-2.0, 4.0]

    monkeypatch.setattr(settings, "reranker_provider", "fastembed")
    monkeypatch.setattr(settings, "rerank_candidate_pool", 2)
    monkeypatch.setattr(reranking, "_reranker", FakeCrossEncoder(settings.reranker_model))
    rows = [(SimpleNamespace(content="unrelated"), 0.04), (SimpleNamespace(content="relevant"), 0.03), (SimpleNamespace(content="tail"), 0.02)]
    output, mode = reranking.rerank("leave entitlement", rows)
    assert mode == "cross-encoder"
    assert [row.content for row, _ in output] == ["relevant", "unrelated", "tail"]


def test_auto_failure_is_cached_and_keeps_rrf_order(monkeypatch):
    class BrokenCrossEncoder:
        def __init__(self, model_name):
            raise RuntimeError("offline")

    monkeypatch.setattr(settings, "reranker_provider", "auto")
    monkeypatch.setattr(reranking, "_reranker", None)
    monkeypatch.setattr(reranking, "_auto_load_failed", False)
    monkeypatch.setattr("fastembed.rerank.cross_encoder.TextCrossEncoder", BrokenCrossEncoder)
    rows = [(SimpleNamespace(content="first"), 0.04), (SimpleNamespace(content="second"), 0.03)]
    assert reranking.rerank("query", rows) == (rows, "rrf-fallback")
    assert reranking.rerank("query", rows) == (rows, "rrf-fallback")
    assert reranking._auto_load_failed


def test_explicit_reranker_initialization_failure_is_actionable(monkeypatch):
    class BrokenCrossEncoder:
        def __init__(self, model_name):
            raise RuntimeError("offline")

    monkeypatch.setattr(settings, "reranker_provider", "fastembed")
    monkeypatch.setattr(reranking, "_reranker", None)
    monkeypatch.setattr("fastembed.rerank.cross_encoder.TextCrossEncoder", BrokenCrossEncoder)
    with pytest.raises(reranking.RerankerConfigurationError, match="RERANKER_PROVIDER=auto"):
        reranking.rerank("query", [(SimpleNamespace(content="a"), 0.1)])


def test_explicit_reranker_inference_failure_is_actionable(monkeypatch):
    class BrokenCrossEncoder:
        def rerank(self, query, documents):
            raise RuntimeError("offline")

    monkeypatch.setattr(settings, "reranker_provider", "fastembed")
    monkeypatch.setattr(reranking, "_reranker", BrokenCrossEncoder())
    with pytest.raises(reranking.RerankerProviderError, match="RERANKER_PROVIDER=auto"):
        reranking.rerank("query", [(SimpleNamespace(content="a"), 0.1)])
