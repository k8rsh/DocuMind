import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from documind.api import app
from documind.config import settings

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client

@pytest.fixture(autouse=True)
def deterministic_provider_defaults(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "none")
    monkeypatch.setattr(settings, "answer_provider", "extractive")
    monkeypatch.setattr(settings, "reranker_provider", "none")

def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_provider_status_exposes_model_state_without_credentials(client, monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "local")
    monkeypatch.setattr(settings, "local_embedding_model", "mock-embed")
    monkeypatch.setattr(settings, "answer_provider", "ollama")
    monkeypatch.setattr(settings, "ollama_model", "qwen2.5:3b")
    monkeypatch.setattr(settings, "ollama_base_url", "http://127.0.0.1:11434")
    monkeypatch.setattr(settings, "reranker_provider", "none")
    monkeypatch.setattr(settings, "openai_api_key", "should-never-be-returned")

    response = client.get("/api/v1/providers")
    assert response.status_code == 200
    result = response.json()
    assert result["embedding"]["model"] == "fastembed:mock-embed"
    assert result["answer"] == {
        "provider": "ollama", "model": "qwen2.5:3b", "status": "configured",
        "connection_checked_on_query": True,
    }
    assert "should-never-be-returned" not in response.text
    assert "ollama_base_url" not in response.text

def test_query_rejects_short_question(client):
    response = client.post("/api/v1/query", json={"question": "hi"})
    assert response.status_code == 422

def test_query_rejects_whitespace_only_question(client):
    response = client.post("/api/v1/query", json={"question": "   "})
    assert response.status_code == 422

def test_embedding_without_credentials_returns_clear_503(client, monkeypatch):
    from documind import api
    monkeypatch.setattr(api.settings, "openai_api_key", None)
    monkeypatch.setattr(api.settings, "embedding_provider", "none")
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "This document has content for an embedding request test.")
    payload = pdf.tobytes()
    pdf.close()
    uploaded = client.post("/api/v1/documents", files={"file": ("embed-test.pdf", payload, "application/pdf")}).json()
    response = client.post(f"/api/v1/documents/{uploaded['id']}/embed")
    assert response.status_code == 503
    assert "No embedding provider" in response.json()["detail"]
    client.delete(f"/api/v1/documents/{uploaded['id']}")

def test_upload_list_query_and_delete_document(client):
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "The staff handbook grants twenty days of annual leave to eligible employees.")
    payload = pdf.tobytes()
    pdf.close()
    uploaded = client.post("/api/v1/documents", files={"file": ("handbook.pdf", payload, "application/pdf")})
    assert uploaded.status_code == 201
    info = uploaded.json()
    assert info["chunk_count"] == 1
    assert client.get("/api/v1/documents").json()[0]["id"] == info["id"]
    result = client.post("/api/v1/query", json={"question": "annual leave days", "top_k": 2})
    assert result.status_code == 200
    assert result.json()["answerability"]["status"] == "unverified"
    assert result.json()["sources"] == []
    assert result.json()["candidates"][0]["page_number"] == 1
    assert "twenty days" in result.json()["candidates"][0]["text"]
    assert "can't verify" in result.json()["answer"].lower()
    assert client.delete(f"/api/v1/documents/{info['id']}").status_code == 204
    assert client.get(f"/api/v1/documents/{info['id']}").status_code == 404

def test_concurrent_duplicate_upload_recovers_when_unique_conflict_occurs_at_flush(client, monkeypatch):
    from sqlalchemy.orm import Session
    from documind import api
    from documind.db import SessionLocal
    from documind.models import Document
    from documind.services.ingestion import sha256_bytes

    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Concurrent duplicate upload recovery test.")
    payload = pdf.tobytes()
    pdf.close()
    digest = sha256_bytes(payload)
    original_flush = Session.flush
    injected = False

    def race_at_flush(session, objects=None):
        nonlocal injected
        if not injected and session.info.get("inject_duplicate_race"):
            injected = True
            with SessionLocal() as competing:
                competing.add(Document(filename="race-winner.pdf", sha256=digest, page_count=1))
                competing.commit()
        return original_flush(session, objects)

    monkeypatch.setattr(Session, "flush", race_at_flush)

    def competing_request_session():
        db = SessionLocal()
        db.info["inject_duplicate_race"] = True
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[api.get_db] = competing_request_session
    try:
        response = client.post(
            "/api/v1/documents",
            files={"file": ("raced-upload.pdf", payload, "application/pdf")},
        )
        assert response.status_code == 201
        result = response.json()
        assert result["duplicate"] is True
        assert result["filename"] == "race-winner.pdf"
    finally:
        app.dependency_overrides.pop(api.get_db, None)
        with SessionLocal() as cleanup:
            cleanup.query(Document).filter_by(sha256=digest).delete()
            cleanup.commit()

def test_query_exposes_only_cited_evidence_as_supporting_sources(client, monkeypatch):
    from documind import api
    from documind.services.answering import AnswerDecision
    monkeypatch.setattr(api, "generate_answer", lambda _question, _candidates: AnswerDecision(
        status="answerable", reason="supported_by_cited_passages", answer="The handbook permits twenty days [1].",
        mode="llm", supporting_indices=(1,),
    ))
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "The handbook grants twenty days of annual leave. Staff submit requests five days ahead.")
    payload = pdf.tobytes()
    pdf.close()
    uploaded = client.post("/api/v1/documents", files={"file": ("supported-sources.pdf", payload, "application/pdf")}).json()
    try:
        result = client.post("/api/v1/query", json={"question": "How many leave days?", "top_k": 5}).json()
        assert result["answerability"]["status"] == "answerable"
        assert len(result["candidates"]) >= 1
        assert len(result["sources"]) == 1
        assert result["sources"][0] == result["candidates"][0]
    finally:
        client.delete(f"/api/v1/documents/{uploaded['id']}")

def test_upload_rejects_non_pdf_and_invalid_pdf(client):
    assert client.post("/api/v1/documents", files={"file": ("note.txt", b"hello", "text/plain")}).status_code == 415
    assert client.post("/api/v1/documents", files={"file": ("broken.pdf", b"not a pdf", "application/pdf")}).status_code == 400

def test_query_empty_document_filter_is_no_evidence(client):
    response = client.post("/api/v1/query", json={"question": "annual leave policy", "document_ids": []})
    assert response.status_code == 200
    assert response.json()["mode"] == "no-answer"
    assert response.json()["answerability"]["status"] == "insufficient_evidence"
    assert response.json()["sources"] == []
    assert response.json()["candidates"] == []

def test_query_rejects_unknown_document_filter(client):
    response = client.post("/api/v1/query", json={"question": "where is this?", "document_ids": [999999]})
    assert response.status_code == 404

@pytest.mark.parametrize(
    ("error_type", "expected_status", "expected_detail"),
    [
        ("configuration", 503, "OPENAI_API_KEY is required"),
        ("provider", 502, "Embedding provider timed out"),
    ],
)
def test_query_returns_actionable_embedding_provider_errors(client, monkeypatch, error_type, expected_status, expected_detail):
    from documind import api
    from documind.services.embeddings import EmbeddingConfigurationError, EmbeddingProviderError

    error = (
        EmbeddingConfigurationError("OPENAI_API_KEY is required for OpenAI embeddings")
        if error_type == "configuration"
        else EmbeddingProviderError("Embedding provider timed out")
    )

    def fail_retrieval(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(api, "retrieve", fail_retrieval)
    response = client.post("/api/v1/query", json={"question": "annual leave policy"})
    assert response.status_code == expected_status
    assert expected_detail in response.json()["detail"]


@pytest.mark.parametrize(
    ("error_class", "expected_status"),
    [("configuration", 503), ("provider", 502)],
)
def test_query_maps_answer_provider_failures_to_http_status(client, monkeypatch, error_class, expected_status):
    from documind import api
    from documind.services.answering import AnswerConfigurationError, AnswerProviderError

    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "The answer provider failure test document contains relevant facts.")
    payload = pdf.tobytes()
    pdf.close()
    uploaded = client.post("/api/v1/documents", files={"file": ("ollama-error.pdf", payload, "application/pdf")}).json()
    exception = (
        AnswerConfigurationError("Cannot reach Ollama at configured base URL")
        if error_class == "configuration"
        else AnswerProviderError("Ollama returned HTTP 503 after retries")
    )
    monkeypatch.setattr(api, "generate_answer", lambda *_args: (_ for _ in ()).throw(exception))
    try:
        response = client.post("/api/v1/query", json={"question": "What facts are described?"})
        assert response.status_code == expected_status
        assert "Ollama" in response.json()["detail"]
    finally:
        client.delete(f"/api/v1/documents/{uploaded['id']}")

def test_document_scope_delete_and_other_document_persistence(client):
    def pdf_with(text):
        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), text)
        payload = pdf.tobytes()
        pdf.close()
        return payload

    first = client.post("/api/v1/documents", files={"file": ("scope-first.pdf", pdf_with("Project Aurora has a cobalt launch marker."), "application/pdf")}).json()
    second = client.post("/api/v1/documents", files={"file": ("scope-second.pdf", pdf_with("Project Birch uses a copper release signal."), "application/pdf")}).json()
    try:
        scoped = client.post("/api/v1/query", json={"question": "What is the cobalt launch marker?", "document_ids": [first["id"]]}).json()
        assert scoped["answerability"]["status"] == "unverified"
        assert scoped["sources"] == []
        assert scoped["candidates"]
        assert {source["document_id"] for source in scoped["candidates"]} == {first["id"]}
        assert client.delete(f"/api/v1/documents/{first['id']}").status_code == 204
        assert client.get(f"/api/v1/documents/{first['id']}").status_code == 404
        still_there = client.get(f"/api/v1/documents/{second['id']}")
        assert still_there.status_code == 200
        after_delete = client.post("/api/v1/query", json={"question": "What is the copper release signal?", "document_ids": [second["id"]]}).json()
        assert after_delete["candidates"]
        assert {source["document_id"] for source in after_delete["candidates"]} == {second["id"]}
    finally:
        client.delete(f"/api/v1/documents/{first['id']}")
        client.delete(f"/api/v1/documents/{second['id']}")

@pytest.mark.parametrize("question", [
    "What was Northstar Learning Lab's annual revenue?",
    "What was Northstar Learning Lab's annual operating profit?",
])
def test_out_of_scope_financial_questions_do_not_promote_topical_passages_to_sources(client, question):
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Northstar Learning Lab publishes its annual course schedule in March. Encrypted platform backups remain available for thirty days.")
    payload = pdf.tobytes()
    pdf.close()
    uploaded = client.post("/api/v1/documents", files={"file": ("northstar-learning-lab.pdf", payload, "application/pdf")}).json()
    try:
        response = client.post("/api/v1/query", json={"question": question, "top_k": 5})
        assert response.status_code == 200
        result = response.json()
        assert result["answerability"]["status"] == "unverified"
        assert result["mode"] == "no-answer"
        assert result["sources"] == []
        assert len(result["candidates"]) <= 5
        assert "not as sources supporting an answer" in result["answer"]
    finally:
        client.delete(f"/api/v1/documents/{uploaded['id']}")


@pytest.mark.parametrize(
    ("error_type", "expected_status"),
    [
        ("configuration", 503),
        ("provider", 502),
    ],
)
def test_explicit_reranker_failure_returns_actionable_http_error(client, monkeypatch, error_type, expected_status):
    from documind import api
    from documind.services.reranking import RerankerConfigurationError, RerankerProviderError

    monkeypatch.setattr(api.settings, "reranker_provider", "fastembed")
    error = (
        RerankerConfigurationError("Check RERANKER_MODEL and set RERANKER_PROVIDER=auto for fallback.")
        if error_type == "configuration"
        else RerankerProviderError("Check model runtime and set RERANKER_PROVIDER=auto for fallback.")
    )

    def fail_retrieval(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(api, "retrieve", fail_retrieval)
    response = client.post("/api/v1/query", json={"question": "annual leave policy"})
    assert response.status_code == expected_status
    assert "RERANKER_PROVIDER=auto" in response.json()["detail"]
