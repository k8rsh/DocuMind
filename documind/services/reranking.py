"""Optional local cross-encoder reranking with an explicit RRF-only fallback."""
from __future__ import annotations

import logging
import math

from documind.config import settings

logger = logging.getLogger(__name__)
_reranker = None
_auto_load_failed = False


class RerankerConfigurationError(RuntimeError):
    """The selected reranker cannot be constructed from local configuration."""


class RerankerProviderError(RuntimeError):
    """The reranker failed or returned an invalid result."""


def rerank(question: str, candidates: list[tuple[object, float]]) -> tuple[list[tuple[object, float]], str]:
    provider = settings.reranker_provider
    if provider == "none" or not candidates:
        return candidates, "rrf"
    try:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
    except ImportError as exc:
        if provider == "fastembed":
            raise RerankerConfigurationError(
                "FastEmbed reranker is unavailable; install requirements-lock.txt or set "
                "RERANKER_PROVIDER=auto to allow RRF fallback."
            ) from exc
        return candidates, "rrf-fallback"

    global _reranker
    global _auto_load_failed
    if provider == "auto" and _auto_load_failed:
        return candidates, "rrf-fallback"

    if _reranker is None:
        try:
            _reranker = TextCrossEncoder(model_name=settings.reranker_model)
        except Exception as exc:
            if provider == "fastembed":
                raise RerankerConfigurationError(
                    f"FastEmbed reranker could not initialize model {settings.reranker_model!r}; "
                    "check the model ID and local cache/network access, or set "
                    "RERANKER_PROVIDER=auto to allow RRF fallback."
                ) from exc
            _auto_load_failed = True
            logger.exception("Automatic cross-encoder initialization failed; preserving RRF order")
            return candidates, "rrf-fallback"

    subset = candidates[: settings.rerank_candidate_pool]
    try:
        scores = [float(value) for value in _reranker.rerank(question, [row.content for row, _ in subset])]
        if len(scores) != len(subset) or not all(math.isfinite(value) for value in scores):
            raise RerankerProviderError(
                "FastEmbed reranker returned invalid scores; check the model output/runtime, or set "
                "RERANKER_PROVIDER=auto to allow RRF fallback."
            )
        rescored = [(row, score) for (row, _), score in zip(subset, scores)]
        rescored.sort(key=lambda item: item[1], reverse=True)
        return rescored + candidates[len(subset):], "cross-encoder"
    except Exception as exc:
        if provider == "fastembed":
            if isinstance(exc, RerankerProviderError):
                raise
            raise RerankerProviderError(
                "FastEmbed reranking failed; check the model runtime and logs, or set "
                "RERANKER_PROVIDER=auto to allow RRF fallback."
            ) from exc
        _auto_load_failed = True
        logger.exception("Automatic cross-encoder failed; preserving RRF order")
        return candidates, "rrf-fallback"
