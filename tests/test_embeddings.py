import sys
from types import SimpleNamespace

import pytest

from documind.config import settings
from documind.services import embeddings


class FakeEmbeddings:
    def __init__(self, data=None, error=None):
        self.data = data or []
        self.error = error
        self.call = None

    def create(self, **kwargs):
        self.call = kwargs
        if self.error:
            raise self.error
        return SimpleNamespace(data=self.data)


def test_openai_embedding_vectors_are_sorted_by_index_and_validated(monkeypatch):
    fake = FakeEmbeddings([
        SimpleNamespace(index=1, embedding=[0.0, 1.0]),
        SimpleNamespace(index=0, embedding=[1.0, 0.0]),
    ])
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(settings, "openai_embedding_model", "mock-model")
    monkeypatch.setattr(embeddings, "client_or_none", lambda: SimpleNamespace(embeddings=fake))
    assert embeddings.embed_texts(["first", "second"]) == [[1.0, 0.0], [0.0, 1.0]]
    assert fake.call["model"] == "mock-model"
    assert fake.call["input"] == ["first", "second"]


def test_empty_embedding_batch_does_not_initialize_provider(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(embeddings, "client_or_none", lambda: pytest.fail("client should not be created"))
    assert embeddings.embed_texts([]) is None


def test_explicit_openai_embedding_without_key_is_actionable(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(embeddings, "client_or_none", lambda: None)
    with pytest.raises(embeddings.EmbeddingConfigurationError, match="OPENAI_API_KEY"):
        embeddings.embed_texts(["text"])


@pytest.mark.parametrize("data", [
    [SimpleNamespace(index=0, embedding=[1.0, 0.0])],
    [SimpleNamespace(index=0, embedding=[float("nan")])],
    [SimpleNamespace(index=0, embedding=["not-a-number"]), SimpleNamespace(index=1, embedding=[1.0])],
    [SimpleNamespace(index=0, embedding=[1.0]), SimpleNamespace(index=1, embedding=[1.0, 0.0])],
    [SimpleNamespace(index=0, embedding=[]), SimpleNamespace(index=1, embedding=[1.0])],
])
def test_malformed_embedding_batches_raise_provider_error(data, monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(embeddings, "client_or_none", lambda: SimpleNamespace(embeddings=FakeEmbeddings(data)))
    with pytest.raises(embeddings.EmbeddingProviderError):
        embeddings.embed_texts(["first", "second"])


def test_openai_embedding_exception_is_wrapped(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "openai")
    monkeypatch.setattr(embeddings, "client_or_none", lambda: SimpleNamespace(embeddings=FakeEmbeddings(error=TimeoutError())))
    with pytest.raises(embeddings.EmbeddingProviderError):
        embeddings.embed_texts(["some text"])


def test_openai_client_uses_configured_timeout_and_retry_count(monkeypatch):
    captured = {}
    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setattr(settings, "openai_api_key", "unit-test-only")
    monkeypatch.setattr(settings, "openai_timeout_seconds", 12.0)
    monkeypatch.setattr(settings, "openai_max_retries", 4)
    embeddings.client_or_none()
    assert captured["timeout"] == 12.0
    assert captured["max_retries"] == 4


def test_none_embedding_provider_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "none")
    assert embeddings.embed_texts(["text"]) is None


def test_auto_provider_falls_back_when_local_weights_are_unavailable(monkeypatch):
    class BrokenLocal:
        def __init__(self, **_kwargs):
            raise OSError("weights unavailable")
    monkeypatch.setitem(sys.modules, "fastembed", SimpleNamespace(TextEmbedding=BrokenLocal))
    monkeypatch.setattr(embeddings, "_local_model", None)
    monkeypatch.setattr(settings, "embedding_provider", "auto")
    monkeypatch.setattr(settings, "openai_api_key", None)
    assert embeddings.embed_texts(["text"]) is None


def test_explicit_local_provider_reports_missing_weights(monkeypatch):
    class BrokenLocal:
        def __init__(self, **_kwargs):
            raise OSError("weights unavailable")
    monkeypatch.setitem(sys.modules, "fastembed", SimpleNamespace(TextEmbedding=BrokenLocal))
    monkeypatch.setattr(embeddings, "_local_model", None)
    monkeypatch.setattr(settings, "embedding_provider", "local")
    with pytest.raises(embeddings.EmbeddingProviderError):
        embeddings.embed_texts(["text"])


def test_local_fastembed_provider_is_deterministic_with_mock(monkeypatch):
    class FakeModel:
        def __init__(self, model_name):
            assert model_name == "mock-local-model"
        def embed(self, texts):
            return [[float(index), 1.0] for index, _ in enumerate(texts)]
    monkeypatch.setattr(settings, "embedding_provider", "local")
    monkeypatch.setattr(settings, "local_embedding_model", "mock-local-model")
    monkeypatch.setattr(embeddings, "_local_model", FakeModel("mock-local-model"))
    assert embeddings.embed_texts(["first", "second"]) == [[0.0, 1.0], [1.0, 1.0]]
