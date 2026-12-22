from __future__ import annotations

from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200):
        self.payload = payload
        self.status_code = status_code
        self.ok = status_code < 400

    def json(self) -> dict[str, Any]:
        return self.payload


def run_frontend(monkeypatch, query_result: dict[str, Any]) -> AppTest:
    monkeypatch.setenv("API_BASE_URL", "http://frontend-test")

    def fake_request(method: str, url: str, **_kwargs: Any) -> FakeResponse:
        if method == "GET" and url.endswith("/api/v1/documents"):
            return FakeResponse([{
                "id": 4,
                "filename": "sample-policy.pdf",
                "page_count": 1,
                "chunk_count": 1,
                "created_at": "2026-12-21T12:00:00",
            }])
        if method == "GET" and url.endswith("/api/v1/providers"):
            return FakeResponse({
                "embedding": {"provider": "none", "model": None},
                "answer": {"provider": "unconfigured", "model": None, "status": "no_answer_provider"},
                "reranker": {"provider": "none", "model": None},
            })
        if method == "POST" and url.endswith("/api/v1/query"):
            return FakeResponse(query_result)
        raise AssertionError(f"Unexpected frontend request: {method} {url}")

    monkeypatch.setattr("requests.request", fake_request)
    app_path = Path(__file__).resolve().parents[1] / "frontend" / "streamlit_app.py"
    return AppTest.from_file(app_path, default_timeout=20).run()


def test_frontend_labels_validated_answer_and_supporting_source(monkeypatch):
    source = {
        "document_id": 4,
        "filename": "sample-policy.pdf",
        "page_number": 1,
        "chunk_index": 0,
        "score": 0.7,
        "text": "Eligible staff receive twenty days of annual leave.",
    }
    app = run_frontend(monkeypatch, {
        "answer": "Eligible staff receive twenty days of annual leave [1].",
        "mode": "llm",
        "answerability": {"status": "answerable", "reason": "supported_by_cited_passage"},
        "sources": [source],
        "candidates": [source],
    })
    app.chat_input[0].set_value("How much leave do eligible staff receive?").run()

    assert not app.exception
    assert any("No answer model is configured" in item.value for item in app.sidebar.info)
    assert any("Answer with validated citations" in item.value for item in app.markdown)
    assert any("Eligible staff receive twenty days" in item.value for item in app.success)
    assert any("Supporting source" in item.label for item in app.expander)


def test_frontend_withholds_answerable_result_without_validated_sources(monkeypatch):
    app = run_frontend(monkeypatch, {
        "answer": "This claim must not be shown.",
        "mode": "llm",
        "answerability": {"status": "answerable", "reason": "supported_by_cited_passage"},
        "sources": [],
        "candidates": [{
            "document_id": 4,
            "filename": "sample-policy.pdf",
            "page_number": 1,
            "chunk_index": 0,
            "score": 0.7,
            "text": "A retrieved passage without a validated citation.",
        }],
    })
    app.chat_input[0].set_value("Tell me the policy claim.").run()

    assert not app.exception
    assert any("Answer not verified" in item.value for item in app.markdown)
    assert any("answer was withheld" in item.value.lower() for item in app.warning)
    assert not any("This claim must not be shown." in item.value for item in app.success)
    assert any("not verified as evidence" in item.label for item in app.expander)


def test_frontend_upload_confirmation_survives_rerun(monkeypatch):
    monkeypatch.setenv("API_BASE_URL", "http://frontend-test")

    def fake_request(method: str, url: str, **_kwargs: Any) -> FakeResponse:
        if method == "GET" and url.endswith("/api/v1/documents"):
            return FakeResponse([])
        if method == "GET" and url.endswith("/api/v1/providers"):
            return FakeResponse({
                "embedding": {"provider": "local", "model": "fastembed:BAAI/bge-small-en-v1.5"},
                "answer": {
                    "provider": "ollama", "model": "qwen2.5:3b", "status": "configured",
                    "connection_checked_on_query": True,
                },
                "reranker": {"provider": "fastembed", "model": "Xenova/ms-marco-MiniLM-L-6-v2"},
            })
        if method == "POST" and url.endswith("/api/v1/documents"):
            return FakeResponse({
                "id": 8,
                "filename": "new-policy.pdf",
                "page_count": 3,
                "chunk_count": 7,
                "duplicate": False,
                "warning": None,
            }, status_code=201)
        raise AssertionError(f"Unexpected frontend request: {method} {url}")

    monkeypatch.setattr("requests.request", fake_request)
    app_path = Path(__file__).resolve().parents[1] / "frontend" / "streamlit_app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    assert any("qwen2.5:3b" in item.value for item in app.sidebar.caption)
    app.file_uploader[0].upload("new-policy.pdf", b"%PDF-1.4 mock upload").run()
    app.button(key="add-to-library").click().run()

    assert not app.exception
    assert any("Added new-policy.pdf · 3 pages · 7 passages" in item.value for item in app.sidebar.success)


def test_compose_has_loopback_port_overrides_and_ui_healthcheck():
    root = Path(__file__).resolve().parents[1]
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert '127.0.0.1:${DOCUMIND_API_PORT:-8000}:8000' in compose
    assert '127.0.0.1:${DOCUMIND_UI_PORT:-8501}:8501' in compose
    assert 'OLLAMA_BASE_URL_DOCKER:-http://host.docker.internal:11434' in compose
    assert "http://127.0.0.1:8501/_stcore/health" in compose
    assert "condition: service_healthy" in compose
