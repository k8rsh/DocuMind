"""Run the small answerability and citation benchmark against a configured Ollama model."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import platform
from pathlib import Path
import statistics
import time

import requests

from documind.config import settings
from documind.services.answering import (
    AnswerConfigurationError,
    AnswerProviderError,
    generate_answer,
)

ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = ROOT / "evaluation" / "answer-benchmark.json"
PASSAGE_PATH = ROOT / "evaluation" / "benchmark.json"


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * fraction)))
    return round(ordered[index], 3)


def run(output: Path) -> dict:
    if settings.answer_provider != "ollama":
        raise SystemExit("Set ANSWER_PROVIDER=ollama to run this live local-model benchmark.")
    dataset_bytes = DATASET_PATH.read_bytes()
    benchmark = json.loads(dataset_bytes)
    passages = {item["id"]: item for item in json.loads(PASSAGE_PATH.read_text(encoding="utf-8"))["passages"]}
    rows = []
    latencies = []
    answerability_correct = 0
    exact_citation_matches = 0
    abstention_expected = 0
    abstention_correct = 0
    for case in benchmark["cases"]:
        evidence = []
        for passage_id in case["passage_ids"]:
            passage = passages[passage_id]
            evidence.append({
                "filename": passage["filename"],
                "page_number": passage["page_number"],
                "text": passage["text"],
                "passage_id": passage_id,
            })
        start = time.perf_counter()
        try:
            decision = generate_answer(case["question"], evidence)
            elapsed_ms = (time.perf_counter() - start) * 1000
            actual_status = decision.status
            actual_citations = [evidence[index - 1]["passage_id"] for index in decision.supporting_indices]
            answer = decision.answer
            reason = decision.reason
        except (AnswerConfigurationError, AnswerProviderError) as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            actual_status = "provider_error"
            actual_citations = []
            answer = type(exc).__name__
            reason = "provider_error"
        expected_answerable = case["answerable"]
        if expected_answerable:
            answerability_ok = actual_status == "answerable"
            citation_ok = set(actual_citations) == set(case["expected_citations"])
            exact_citation_matches += int(citation_ok)
        else:
            abstention_expected += 1
            answerability_ok = actual_status in {"insufficient_evidence", "ambiguous", "contradictory"}
            citation_ok = None
            abstention_correct += int(answerability_ok)
        answerability_correct += int(answerability_ok)
        latencies.append(elapsed_ms)
        rows.append({
            "id": case["id"],
            "category": case["category"],
            "question": case["question"],
            "expected_answerable": expected_answerable,
            "expected_citations": case["expected_citations"],
            "actual_status": actual_status,
            "actual_reason": reason,
            "actual_citations": actual_citations,
            "answerability_correct": answerability_ok,
            "citation_set_exact": citation_ok,
            "runtime_quote_validation": actual_status == "answerable",
            "latency_ms": round(elapsed_ms, 3),
            "answer": answer,
        })
    answerable_rows = [row for row in rows if row["expected_answerable"]]
    model_digest = None
    model_modified_at = None
    try:
        response = requests.get(f"{settings.ollama_base_url}/api/tags", timeout=5)
        response.raise_for_status()
        available_models = response.json().get("models", [])
        installed = next((model for model in available_models if model.get("name") == settings.ollama_model), None)
        if installed:
            model_digest = installed.get("digest")
            model_modified_at = installed.get("modified_at")
    except (requests.RequestException, ValueError, AttributeError):
        pass
    result = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": settings.ollama_model,
        "model_digest": model_digest,
        "model_modified_at": model_modified_at,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "ollama_host_scope": "localhost or configured host; URL and credentials are not recorded",
        "provider_timeout_seconds": settings.ollama_timeout_seconds,
        "provider_max_retries": settings.ollama_max_retries,
        "answering_source_sha256": hashlib.sha256((ROOT / "documind" / "services" / "answering.py").read_bytes()).hexdigest(),
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "case_count": len(rows),
        "answerability_accuracy": round(answerability_correct / len(rows), 4) if rows else None,
        "answerable_case_count": len(answerable_rows),
        "answerable_case_accuracy": round(sum(row["answerability_correct"] for row in answerable_rows) / len(answerable_rows), 4) if answerable_rows else None,
        "exact_citation_set_accuracy_on_answerable_cases": round(exact_citation_matches / len(answerable_rows), 4) if answerable_rows else None,
        "expected_abstention_count": abstention_expected,
        "correct_expected_abstentions": abstention_correct,
        "median_latency_ms": round(statistics.median(latencies), 3) if latencies else None,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "resource_measurement": "Response latency only; process RSS and hardware utilization were not measured.",
        "limitations": [
            "Ten synthetic, manually labelled cases are a smoke benchmark, not a representative test of factuality or general model quality.",
            "Citation set correctness is exact passage-ID matching; a human must still review contextual entailment.",
            "The evaluation uses only supplied evidence and excludes retrieval quality, UI time, model loading and concurrent users.",
            "A withheld unverified result is not counted as a correct semantic abstention.",
        ],
        "cases": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "answer-results-ollama.json")
    args = parser.parse_args()
    result = run(args.output)
    print(json.dumps({key: result[key] for key in (
        "generated_at_utc", "model", "case_count", "answerability_accuracy",
        "answerable_case_accuracy", "exact_citation_set_accuracy_on_answerable_cases",
        "correct_expected_abstentions", "expected_abstention_count", "median_latency_ms", "p95_latency_ms",
    )}, indent=2))
    for case in result["cases"]:
        print(f"{case['id']}: {case['actual_status']} citations={case['actual_citations']} "
              f"latency_ms={case['latency_ms']:.1f} answerability_correct={case['answerability_correct']}")


if __name__ == "__main__":
    main()
