"""Validated OpenAI and FastEmbed embedding adapters."""
from __future__ import annotations

import logging
import math
from typing import Any

from documind.config import settings

logger = logging.getLogger(__name__)
_local_model = None
_auto_load_failed = False


class EmbeddingConfigurationError(RuntimeError):
    """The selected embedding provider is not configured or installed."""


class EmbeddingProviderError(RuntimeError):
    """The embedding provider failed or returned invalid vectors."""


def client_or_none():
    if not settings.openai_api_key:
        return None
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise EmbeddingConfigurationError("Install the project requirements to use OpenAI") from exc
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout_seconds,
        max_retries=settings.openai_max_retries,
    )


def selected_embedding_model() -> str | None:
    provider = settings.embedding_provider
    if provider == "none":
        return None
    if provider == "openai" or (provider == "auto" and settings.openai_api_key):
        return f"openai:{settings.openai_embedding_model}"
    return f"fastembed:{settings.local_embedding_model}"


def _validated_vectors(vectors: list[Any], expected_count: int) -> list[list[float]]:
    if len(vectors) != expected_count:
        raise EmbeddingProviderError("Embedding provider returned an incomplete vector batch")
    output: list[list[float]] = []
    dimensions = None
    for vector in vectors:
        values = [float(value) for value in vector]
        if not values or not all(math.isfinite(value) for value in values):
            raise EmbeddingProviderError("Embedding provider returned an invalid vector")
        dimensions = dimensions or len(values)
        if len(values) != dimensions:
            raise EmbeddingProviderError("Embedding provider returned inconsistent vector dimensions")
        output.append(values)
    return output


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    if not texts:
        return None
    provider = settings.embedding_provider
    if provider == "none":
        return None
    if provider == "openai" or (provider == "auto" and settings.openai_api_key):
        client = client_or_none()
        if client is None:
            raise EmbeddingConfigurationError("OPENAI_API_KEY is required for OpenAI embeddings")
        try:
            response = client.embeddings.create(model=settings.openai_embedding_model, input=texts)
            data = sorted(response.data, key=lambda item: getattr(item, "index", 0))
            return _validated_vectors([item.embedding for item in data], len(texts))
        except EmbeddingProviderError:
            raise
        except Exception as exc:
            raise EmbeddingProviderError("OpenAI embedding request failed") from exc
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:
        raise EmbeddingConfigurationError("FastEmbed is missing; install requirements-lock.txt") from exc
    global _local_model
    global _auto_load_failed
    if provider == "auto" and _auto_load_failed:
        return None
    try:
        if _local_model is None:
            _local_model = TextEmbedding(model_name=settings.local_embedding_model)
        vectors = list(_local_model.embed(texts))
        return _validated_vectors(vectors, len(texts))
    except EmbeddingProviderError:
        raise
    except Exception as exc:
        if provider == "auto":
            _auto_load_failed = True
            logger.warning("Automatic local embeddings unavailable; continuing with lexical retrieval (%s)", type(exc).__name__)
            return None
        raise EmbeddingProviderError("FastEmbed model could not generate vectors") from exc


def embed_query(text: str) -> list[float] | None:
    vectors = embed_texts([text])
    return vectors[0] if vectors else None
