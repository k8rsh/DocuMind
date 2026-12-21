"""Run a local HTTP and Streamlit smoke pass without requiring API credentials."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any

import pymupdf
import requests

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_http(url: str, process: subprocess.Popen, timeout: float = 30) -> requests.Response:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Process exited early with status {process.returncode}")
        try:
            return requests.get(url, timeout=1)
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(0.2)
    raise TimeoutError(f"Timed out waiting for {url}: {last_error}")


def make_pdf() -> bytes:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Annual leave allowance is twenty days for eligible staff.")
    pdf.new_page().insert_text((72, 72), "The expense process requires a manager approval.")
    data = pdf.tobytes()
    pdf.close()
    return data


def make_northstar_pdf() -> bytes:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Northstar Learning Lab publishes its annual course schedule in March. The platform retains encrypted backups for thirty days.")
    data = pdf.tobytes()
    pdf.close()
    return data


def make_verification_database() -> tuple[tempfile.TemporaryDirectory, Path]:
    """Return a unique disposable database path outside the project checkout."""
    directory = tempfile.TemporaryDirectory(prefix="documind-live-")
    return directory, Path(directory.name) / "live_verification.db"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"PASS {message}")


def main() -> int:
    api_port, ui_port = free_port(), free_port()
    database_directory, database = make_verification_database()
    env = os.environ.copy()
    env.update({
        "DATABASE_URL": f"sqlite:///{database.as_posix()}",
        "MAX_UPLOAD_MB": "20",
        "CHUNK_SIZE": "1000",
        "CHUNK_OVERLAP": "150",
        "DEFAULT_TOP_K": "5",
        "OPENAI_API_KEY": "",
        "EMBEDDING_PROVIDER": "none",
        "RERANKER_PROVIDER": "none",
        "API_BASE_URL": f"http://127.0.0.1:{api_port}",
        "STREAMLIT_BROWSER_GATHER_USAGE_STATS": "false",
    })
    api_cmd = [sys.executable, "-m", "uvicorn", "documind.api:app", "--host", "127.0.0.1", "--port", str(api_port), "--log-level", "warning"]
    ui_cmd = [sys.executable, "-m", "streamlit", "run", "frontend/streamlit_app.py", "--server.address=127.0.0.1", f"--server.port={ui_port}", "--server.headless=true", "--browser.gatherUsageStats=false"]
    api: subprocess.Popen | None = None
    ui: subprocess.Popen | None = None
    try:
        api = subprocess.Popen(api_cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{api_port}"
        require(wait_http(f"{base}/health", api).json()["status"] == "ok", "live GET /health")
        require(requests.get(f"{base}/openapi.json", timeout=5).status_code == 200, "live OpenAPI schema endpoint")
        require(requests.get(f"{base}/docs", timeout=5).status_code == 200, "live interactive API docs endpoint")
        require(requests.get(f"{base}/api/v1/documents", timeout=5).status_code == 200, "live GET document collection")
        require(requests.get(f"{base}/api/v1/documents/987654", timeout=5).status_code == 404, "live GET unknown document")
        require(requests.delete(f"{base}/api/v1/documents/987654", timeout=5).status_code == 404, "live DELETE unknown document")
        require(requests.post(f"{base}/api/v1/documents/987654/embed", timeout=5).status_code == 404, "live POST embedding endpoint")
        require(requests.post(f"{base}/api/v1/documents", files={"file": ("x.txt", b"no", "text/plain")}, timeout=5).status_code == 415, "live upload rejects non-PDF")
        require(requests.post(f"{base}/api/v1/documents", files={"file": ("broken.pdf", b"not a PDF", "application/pdf")}, timeout=5).status_code == 400, "live upload rejects malformed PDF")
        oversized = b"%PDF-1.4 " + b"x" * (20 * 1024 * 1024)
        require(requests.post(f"{base}/api/v1/documents", files={"file": ("oversized.pdf", oversized, "application/pdf")}, timeout=20).status_code == 413, "live upload enforces configured size limit")
        require(requests.post(f"{base}/api/v1/query", json={"question": "   "}, timeout=5).status_code == 422, "live query rejects blank question")
        empty_query = requests.post(f"{base}/api/v1/query", json={"question": "annual leave", "document_ids": []}, timeout=5).json()
        require(empty_query["answerability"]["status"] == "insufficient_evidence" and empty_query["candidates"] == [], "live query handles empty document selection")

        pdf_data = make_pdf()
        upload = requests.post(f"{base}/api/v1/documents", files={"file": ("staff-policy.pdf", pdf_data, "application/pdf")}, timeout=10)
        require(upload.status_code == 201 and upload.json()["page_count"] == 2 and upload.json()["chunk_count"] == 2, "live PDF parsing and page-aware chunking")
        document_id = upload.json()["id"]
        duplicate = requests.post(f"{base}/api/v1/documents", files={"file": ("staff-policy-copy.pdf", pdf_data, "application/pdf")}, timeout=10)
        require(duplicate.status_code == 201 and duplicate.json()["duplicate"] is True and duplicate.json()["id"] == document_id, "live SHA-256 duplicate detection")
        detail = requests.get(f"{base}/api/v1/documents/{document_id}", timeout=5)
        require(detail.status_code == 200 and [c["page_number"] for c in detail.json()["chunks"]] == [1, 2], "live persisted document and chunk metadata")
        query = requests.post(f"{base}/api/v1/query", json={"question": "annual leave allowance", "top_k": 3}, timeout=10)
        require(query.status_code == 200 and query.json()["answerability"]["status"] == "unverified" and query.json()["sources"] == [] and query.json()["candidates"][0]["page_number"] == 1, "live retrieval separates candidate passages from supporting sources")
        require("can't verify" in query.json()["answer"].lower() and "twenty days" not in query.json()["answer"], "live query abstains when no answerability provider is configured")
        require(requests.post(f"{base}/api/v1/documents/{document_id}/embed", timeout=5).status_code == 503, "live embedding endpoint reports missing credentials/provider")

        demo_directory = ROOT / "demo" / "sample_docs"
        demo_uploads = []
        for demo_pdf in sorted(demo_directory.glob("*.pdf")):
            with demo_pdf.open("rb") as stream:
                response = requests.post(f"{base}/api/v1/documents", files={"file": (demo_pdf.name, stream, "application/pdf")}, timeout=10)
            require(response.status_code == 201 and response.json()["page_count"] == 2, f"live portfolio PDF ingests: {demo_pdf.name}")
            demo_uploads.append(response.json()["id"])
        require(len(demo_uploads) == 4, "live portfolio demo includes four sample documents")
        cross_document = requests.post(f"{base}/api/v1/query", json={
            "question": "For travel expenses and purchases, what receipt deadline and approval threshold apply?",
            "top_k": 10,
            "document_ids": demo_uploads,
        }, timeout=10)
        require(cross_document.status_code == 200 and {"travel_standard.pdf", "purchasing_rules.pdf"}.issubset({s["filename"] for s in cross_document.json()["candidates"]}), "live multi-document query returns candidates from both selected portfolio documents")
        northstar_upload = requests.post(f"{base}/api/v1/documents", files={"file": ("northstar-learning-lab.pdf", make_northstar_pdf(), "application/pdf")}, timeout=10)
        require(northstar_upload.status_code == 201, "live Northstar regression PDF ingests")
        revenue_query = requests.post(f"{base}/api/v1/query", json={
            "question": "What was Northstar Learning Lab's annual revenue?",
            "top_k": 5,
            "document_ids": [northstar_upload.json()["id"]],
        }, timeout=10)
        revenue_result = revenue_query.json()
        require(revenue_query.status_code == 200 and revenue_result["answerability"]["status"] == "unverified", "live Northstar annual-revenue query is explicitly not verified")
        require(revenue_result["mode"] == "no-answer" and revenue_result["sources"] == [] and revenue_result["candidates"], "live Northstar query abstains and labels topical matches as candidates only")

        ui = subprocess.Popen(ui_cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        ui_base = f"http://127.0.0.1:{ui_port}"
        require(wait_http(ui_base, ui).status_code == 200, "live Streamlit frontend serves its app page")
        os.environ["API_BASE_URL"] = base
        from streamlit.testing.v1 import AppTest
        app_test = AppTest.from_file(str(ROOT / "frontend" / "streamlit_app.py"), default_timeout=20).run()
        require(not app_test.exception, "Streamlit script renders while connected to the live API")
        rendered_text = [getattr(item, "value", "") for item in app_test.get("markdown")]
        if not any("staff-policy.pdf" in value for value in rendered_text):
            print("Streamlit rendered markdown:", rendered_text)
            print("Streamlit warnings:", [item.value for item in app_test.warning])
        require(any("staff-policy.pdf" in value for value in rendered_text), "Streamlit shows the live indexed document")
        app_test.chat_input[0].set_value("annual leave allowance").run()
        require(len(app_test.session_state.chat_turns) == 1, "Streamlit records one chat turn per submission")
        app_test.run()
        require(len(app_test.session_state.chat_turns) == 1, "Streamlit does not duplicate a chat turn on rerun")
        require(not app_test.exception, "Streamlit query action completes against the live API")
        require(any("can't verify" in item.value.lower() for item in app_test.warning), "Streamlit displays an answerability warning")
        require(any("twenty days" in getattr(item, "value", "") for item in app_test.get("markdown")), "Streamlit displays a retrieved candidate separately from an answer")
        app_test.chat_input[0].set_value("What was Northstar Learning Lab's annual revenue?").run()
        require(len(app_test.session_state.chat_turns) == 2, "Streamlit records the next question as one new turn")
        warning_text = " ".join(item.value for item in app_test.warning).lower()
        require("can't verify" in warning_text, "Streamlit explicitly abstains on the Northstar revenue question")
        require(any("annual course schedule" in getattr(item, "value", "") for item in app_test.get("markdown")), "Streamlit labels the Northstar passage as a candidate")
        require(not any("Supporting sources" in getattr(item, "value", "") for item in app_test.get("markdown")), "Streamlit does not show supporting sources for the revenue abstention")

        api.terminate()
        api.wait(timeout=10)
        api = subprocess.Popen(api_cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        require(wait_http(f"{base}/api/v1/documents/{document_id}", api).status_code == 200, "live SQLite persistence survives API restart")
        require(requests.delete(f"{base}/api/v1/documents/{document_id}", timeout=5).status_code == 204, "live DELETE document")
        require(requests.get(f"{base}/api/v1/documents/{document_id}", timeout=5).status_code == 404, "live deletion removes document")
        print("Live HTTP and Streamlit verification passed.")
        return 0
    finally:
        for process in (ui, api):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
        for _ in range(20):
            try:
                database.unlink(missing_ok=True)
                break
            except PermissionError:
                time.sleep(0.1)
        else:
            print(f"Verification database remains because Windows reports an open handle: {database}")
        try:
            database_directory.cleanup()
        except PermissionError:
            print(f"Verification temporary directory remains because Windows reports an open handle: {database.parent}")


if __name__ == "__main__":
    raise SystemExit(main())
