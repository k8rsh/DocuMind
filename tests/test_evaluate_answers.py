from pathlib import Path

import requests

from scripts import evaluate_answers


def test_provider_error_artifact_redacts_endpoint_details(tmp_path: Path, monkeypatch):
    secret_host = "http://private-ollama.internal:11434"
    monkeypatch.setattr(evaluate_answers.settings, "answer_provider", "ollama")
    monkeypatch.setattr(evaluate_answers.settings, "ollama_model", "qwen2.5:3b")

    def fail_answer(*_args):
        raise evaluate_answers.AnswerConfigurationError(f"Cannot reach Ollama at {secret_host}")

    monkeypatch.setattr(evaluate_answers, "generate_answer", fail_answer)
    monkeypatch.setattr(
        evaluate_answers.requests,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(requests.ConnectionError("offline")),
    )
    output = tmp_path / "answer-results.json"

    result = evaluate_answers.run(output)

    assert result["cases"][0]["actual_status"] == "provider_error"
    assert result["cases"][0]["answer"] == "AnswerConfigurationError"
    assert secret_host not in output.read_text(encoding="utf-8")
