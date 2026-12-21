from types import SimpleNamespace
import pytest
from documind.config import settings
from documind.services.reranking import RerankerProviderError
from documind.services import retrieval
from documind.services.retrieval import lexical_scores, cosine, reciprocal_rank_fusion

def test_lexical_ranking_prefers_matching_chunk():
    rows = [
        SimpleNamespace(id=1, content="annual leave policy provides twenty days"),
        SimpleNamespace(id=2, content="database indexing and query optimization"),
    ]
    ranked = lexical_scores("annual leave policy", rows)
    assert ranked[0][0].id == 1

def test_cosine_similarity():
    assert cosine([1, 0], [1, 0]) == 1
    assert cosine([1, 0], [0, 1]) == 0
    assert cosine([1, 0], [1]) == 0

def test_lexical_search_has_no_match_for_unrelated_question():
    row = SimpleNamespace(id=1, content="annual leave policy provides twenty days")
    assert lexical_scores("quantum mechanics", [row]) == []

class FakeQuery:
    def __init__(self, rows):
        self.rows = rows
    def join(self, _model):
        return self
    def all(self):
        return self.rows

class FakeDB:
    def __init__(self, rows):
        self.rows = rows
    def query(self, _model):
        return FakeQuery(self.rows)

def test_dense_retrieval_discards_nonpositive_similarity(monkeypatch):
    row = SimpleNamespace(id=1, document_id=1, content="completely different phrase", embedding=[0, 1])
    monkeypatch.setattr(retrieval, "embed_query", lambda _question: [1, 0])
    monkeypatch.setattr(retrieval, "selected_embedding_model", lambda: "test:unit")
    monkeypatch.setattr(retrieval, "rerank", lambda _question, candidates: (candidates, "test"))
    assert retrieval.retrieve(FakeDB([row]), "annual leave policy", 5) == []

def test_reciprocal_rank_fusion_rewards_consensus_and_deduplicates():
    rows = [SimpleNamespace(id=i, content=str(i)) for i in (1, 2, 3)]
    fused = reciprocal_rank_fusion([(rows[0], 10), (rows[1], 9)], [(rows[2], 1), (rows[0], .5)])
    assert [row.id for row, _ in fused] == [1, 3, 2]
    assert len({row.id for row, _ in fused}) == 3

def test_dense_retrieval_keeps_similar_candidate(monkeypatch):
    row = SimpleNamespace(id=1, document_id=1, content="employee time away", embedding={"model": "test:unit", "vector": [0.8, 0.6]})
    monkeypatch.setattr(retrieval, "embed_query", lambda _question: [1, 0])
    monkeypatch.setattr(retrieval, "selected_embedding_model", lambda: "test:unit")
    monkeypatch.setattr(retrieval, "rerank", lambda _question, candidates: (candidates, "test"))
    matches = retrieval.retrieve(FakeDB([row]), "annual leave policy", 5)
    assert matches and matches[0][0].id == 1


def test_retrieve_propagates_explicit_reranker_failure(monkeypatch):
    row = SimpleNamespace(id=1, document_id=1, content="annual leave policy provides twenty days", embedding=None)
    monkeypatch.setattr(settings, "reranker_provider", "fastembed")
    monkeypatch.setattr(retrieval, "embed_query", lambda _question: None)
    monkeypatch.setattr(retrieval, "selected_embedding_model", lambda: None)
    monkeypatch.setattr(
        retrieval, "rerank",
        lambda _question, _candidates: (_ for _ in ()).throw(RerankerProviderError("reranker failed")),
    )
    with pytest.raises(RerankerProviderError, match="reranker failed"):
        retrieval.retrieve(FakeDB([row]), "annual leave", 1)


def test_retrieve_preserves_rrf_when_automatic_reranking_fails(monkeypatch):
    row = SimpleNamespace(id=1, document_id=1, content="annual leave policy provides twenty days", embedding=None)
    monkeypatch.setattr(settings, "reranker_provider", "auto")
    monkeypatch.setattr(retrieval, "embed_query", lambda _question: None)
    monkeypatch.setattr(retrieval, "selected_embedding_model", lambda: None)
    monkeypatch.setattr(
        retrieval, "rerank",
        lambda _question, _candidates: (_ for _ in ()).throw(RuntimeError("optional failure")),
    )
    matches = retrieval.retrieve(FakeDB([row]), "annual leave", 1)
    assert len(matches) == 1
    assert matches[0][0] is row
