"""DocuMind's Streamlit chat and document library."""
from __future__ import annotations

import os
from typing import Any

import requests
import streamlit as st


API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
REQUEST_TIMEOUT = (5, 120)

st.set_page_config(page_title="DocuMind · PDF assistant", page_icon="📚", layout="wide")


def api_request(method: str, path: str, **kwargs: Any) -> requests.Response:
    """Send one API request and raise a concise, non-secret-bearing error."""
    try:
        response = requests.request(method, f"{API_BASE_URL}{path}", timeout=REQUEST_TIMEOUT, **kwargs)
    except requests.RequestException as exc:
        raise RuntimeError("The API could not be reached. Check that the backend is running.") from exc
    if not response.ok:
        try:
            detail = response.json().get("detail", "")
        except (ValueError, AttributeError):
            detail = ""
        if isinstance(detail, list):
            detail = "; ".join(str(item.get("msg", "Request validation failed")) for item in detail)
        message = str(detail).strip() or f"Request failed with HTTP {response.status_code}."
        raise RuntimeError(message)
    return response


def list_documents() -> list[dict[str, Any]]:
    return api_request("GET", "/api/v1/documents").json()


def get_provider_status() -> dict[str, Any]:
    return api_request("GET", "/api/v1/providers").json()


def source_key(source: dict[str, Any]) -> tuple[Any, ...]:
    return (
        source.get("document_id"), source.get("page_number"),
        source.get("chunk_index"), source.get("text"),
    )


def render_passage(label: str, passage: dict[str, Any], *, cited: bool = False) -> None:
    filename = passage.get("filename", "Document")
    page = passage.get("page_number", "?")
    title = f"{label} · {filename} · page {page}"
    with st.expander(title):
        st.caption(
            f"Document {passage.get('document_id', '?')} · passage "
            f"{passage.get('chunk_index', '?')}"
        )
        st.write(passage.get("text", "No passage text was returned."))
        if cited:
            st.caption("This passage was cited by the answer. Review its context before relying on the claim.")


def render_result(result: dict[str, Any]) -> None:
    answerability = result.get("answerability") or {}
    status = answerability.get("status", "unverified")
    sources = result.get("sources") or []
    candidates = result.get("candidates") or []
    answer = result.get("answer") or "No answer text was returned."

    if status == "answerable" and sources:
        st.markdown("**Answer with validated citations**")
        st.success(answer)
        st.caption(
            "The answer provider judged the evidence sufficient and the cited quotes passed "
            "runtime validation. Check source context for interpretation."
        )
        st.markdown("**Supporting sources**")
        for index, source in enumerate(sources, start=1):
            render_passage(f"[{index}] Supporting source", source, cited=True)

        cited_keys = {source_key(source) for source in sources}
        other_candidates = [item for item in candidates if source_key(item) not in cited_keys]
        if other_candidates:
            with st.expander(f"Other retrieved candidates · {len(other_candidates)} not cited"):
                st.caption("These passages were retrieved but were not used as supporting sources.")
                for index, item in enumerate(other_candidates, start=1):
                    render_passage(f"Candidate {index}", item)
        return

    if status == "answerable" and not sources:
        status = "unverified"
        answer = "The answer was withheld because the provider returned no validated supporting citation."
        answerability = {**answerability, "reason": "missing_validated_citations"}

    labels = {
        "insufficient_evidence": "Insufficient evidence",
        "ambiguous": "Question needs clarification",
        "contradictory": "Sources conflict",
        "unverified": "Answer not verified",
    }
    st.markdown(f"**{labels.get(status, 'Answer not available')}**")
    st.warning(answer)
    reason = answerability.get("reason")
    if reason:
        st.caption(f"Decision: {reason.replace('_', ' ')}")
    if candidates:
        with st.expander(f"Retrieved candidates · {len(candidates)} not verified as evidence"):
            st.caption(
                "Search matches can be topically related without supporting the answer. "
                "These passages are not cited sources."
            )
            for index, item in enumerate(candidates, start=1):
                render_passage(f"Candidate {index}", item)
    else:
        st.info("No passages were retrieved from the selected documents.")


def handle_upload(uploaded_file: Any) -> None:
    if uploaded_file is None:
        return
    with st.spinner(f"Indexing {uploaded_file.name}…"):
        response = api_request(
            "POST", "/api/v1/documents",
            files={"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")},
        )
    item = response.json()
    if item.get("duplicate"):
        st.session_state.library_notice = ("info", f"{item['filename']} is already in your library; existing entry was kept.")
    else:
        st.session_state.library_notice = (
            "success",
            f"Added {item['filename']} · {item['page_count']} pages · "
            f"{item['chunk_count']} passages",
        )
    if item.get("warning"):
        st.session_state.library_warning = item["warning"]
    st.rerun()


def render_library(documents: list[dict[str, Any]]) -> None:
    st.sidebar.subheader("Document library")
    if not documents:
        st.sidebar.info("Your library is empty. Add a PDF to begin.")
        return

    for document in documents:
        doc_id = document["id"]
        with st.sidebar.container(border=True):
            st.markdown(f"**{document['filename']}**")
            st.caption(
                f"{document['page_count']} pages · {document['chunk_count']} passages · "
                f"added {document['created_at'][:10]}"
            )
            col_embed, col_delete = st.columns(2)
            if col_embed.button("Create vectors", key=f"embed-{doc_id}", disabled=document["chunk_count"] == 0, width="stretch"):
                try:
                    with st.spinner("Creating local or provider embeddings…"):
                        result = api_request("POST", f"/api/v1/documents/{doc_id}/embed").json()
                    st.sidebar.success(f"Created {result['embedded_chunks']} vectors.")
                except RuntimeError as exc:
                    st.sidebar.error(f"Vector creation failed: {exc}")
            confirm_delete = st.checkbox(
                "Confirm deletion", key=f"confirm-delete-{doc_id}",
                help="Deleting removes this document and its stored passages.",
            )
            if col_delete.button("Delete", key=f"delete-{doc_id}", disabled=not confirm_delete, width="stretch"):
                try:
                    api_request("DELETE", f"/api/v1/documents/{doc_id}")
                    st.session_state.chat_turns = [
                        turn for turn in st.session_state.get("chat_turns", [])
                        if doc_id not in turn.get("document_ids", [])
                    ]
                    st.session_state.library_notice = ("success", f"Deleted {document['filename']}.")
                    st.rerun()
                except RuntimeError as exc:
                    st.sidebar.error(f"Delete failed: {exc}")


st.title("DocuMind")
st.caption("Ask questions about your PDFs. Every response shows whether its passages support an answer.")

notice = st.session_state.pop("library_notice", None)
if notice:
    level, message = notice
    getattr(st.sidebar, level)(message)
warning = st.session_state.pop("library_warning", None)
if warning:
    st.sidebar.warning(warning)

if "chat_turns" not in st.session_state:
    st.session_state.chat_turns = []

try:
    documents = list_documents()
    provider_status = get_provider_status()
    api_available = True
except RuntimeError as exc:
    documents = []
    provider_status = None
    api_available = False
    st.sidebar.error(str(exc))
    st.sidebar.caption("Start FastAPI, then refresh this page.")

with st.sidebar:
    st.header("Knowledge base")
    if api_available and provider_status:
        st.subheader("Provider status")
        embedding = provider_status.get("embedding", {})
        answer = provider_status.get("answer", {})
        reranker = provider_status.get("reranker", {})
        st.caption(f"Embeddings: {embedding.get('model') or embedding.get('provider', 'unknown')}")
        if answer.get("status") == "missing_credentials":
            st.warning("OpenAI answer provider needs OPENAI_API_KEY.")
        elif answer.get("status") == "no_answer_provider":
            st.info("No answer model is configured; retrieval candidates will remain unverified.")
        else:
            answer_label = answer.get("model") or answer.get("provider", "unknown")
            st.caption(f"Answer model: {answer_label}")
            if answer.get("connection_checked_on_query"):
                st.caption("Ollama connection is checked when a question is submitted.")
        reranker_label = reranker.get("model") or reranker.get("provider", "unknown")
        st.caption(f"Reranker: {reranker_label}")
    top_k = st.slider("Retrieved passages", min_value=1, max_value=10, value=5, help="How many candidate passages to inspect for each question.")
    with st.expander("Add a PDF", expanded=False):
        uploaded = st.file_uploader(
            "Choose a PDF", type=["pdf"], key="pdf-upload",
            help="PDF text is extracted and indexed by the local API.",
        )
        if st.button("Add to library", key="add-to-library", type="primary", disabled=uploaded is None or not api_available, width="stretch"):
            try:
                handle_upload(uploaded)
            except RuntimeError as exc:
                st.error(f"Upload failed: {exc}")

render_library(documents)

if documents:
    document_names = {item["id"]: item["filename"] for item in documents}
    all_ids = [item["id"] for item in documents]
    selected_ids = st.multiselect(
        "Search in",
        options=all_ids,
        default=all_ids,
        format_func=lambda doc_id: document_names[doc_id],
        help="Choose which documents are allowed to contribute passages to this conversation.",
    )
else:
    document_names = {}
    selected_ids = []
    st.info("Add a PDF in the sidebar to start asking questions.")

total_chunks = sum(item["chunk_count"] for item in documents)
metrics = st.columns(3)
metrics[0].metric("Documents", len(documents))
metrics[1].metric("Indexed passages", total_chunks)
metrics[2].metric("Search scope", len(selected_ids))

with st.expander("How evidence labels work"):
    st.markdown(
        "- **Answer with validated citations:** the configured answer provider judged the evidence sufficient, "
        "and citation quotes passed runtime checks. Review source context.\n"
        "- **Insufficient, ambiguous, or conflicting:** no answer is presented as supported.\n"
        "- **Unverified:** no answerability provider is available or its decision could not be validated.\n"
        "- **Retrieved candidates:** search matches only. They may be related to the question without supporting it."
    )

if st.session_state.chat_turns:
    for turn in st.session_state.chat_turns:
        with st.chat_message("user"):
            st.markdown(turn["question"])
            scope = [document_names.get(doc_id, f"Document {doc_id}") for doc_id in turn.get("document_ids", [])]
            st.caption(f"Searched: {', '.join(scope)}" if scope else "Searched: no documents selected")
        with st.chat_message("assistant"):
            if turn.get("error"):
                st.error(turn["error"])
            else:
                render_result(turn["result"])

prompt = st.chat_input("Ask a question about the selected PDFs…", disabled=not api_available)
if prompt:
    turn = {"question": prompt, "document_ids": list(selected_ids)}
    if not selected_ids:
        turn["result"] = {
            "answer": "Select at least one indexed document before asking a question.",
            "answerability": {"status": "insufficient_evidence", "reason": "empty_document_selection"},
            "sources": [], "candidates": [],
        }
    else:
        try:
            with st.spinner("Searching the selected PDFs and checking answerability…"):
                turn["result"] = api_request(
                    "POST", "/api/v1/query",
                    json={"question": prompt, "top_k": top_k, "document_ids": selected_ids},
                ).json()
        except RuntimeError as exc:
            turn["error"] = f"Query failed: {exc}"
    st.session_state.chat_turns.append(turn)
    st.rerun()

if st.session_state.chat_turns:
    if st.button("Clear conversation", help="Remove this conversation from the current browser session."):
        st.session_state.chat_turns = []
        st.rerun()
