from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Depends, File, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from documind.config import settings
from documind.db import Base, engine, get_db
from documind.models import Document, Chunk
from documind.schemas import QueryRequest
from documind.services.ingestion import extract_pages, chunk_pages, sha256_bytes, IngestionError
from documind.services.embeddings import (
    EmbeddingConfigurationError,
    EmbeddingProviderError,
    embed_texts,
    selected_embedding_model,
)
from documind.services.retrieval import retrieve
from documind.services.reranking import RerankerConfigurationError, RerankerProviderError
from documind.services.answering import AnswerConfigurationError, AnswerProviderError, generate_answer

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("documind.api")

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    logger.info("DocuMind API ready")
    yield

app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan,
              description="Local-first RAG document assistant with hybrid retrieval.")

@app.get("/health")
def health():
    return {"status": "ok", "service": settings.app_name}

@app.get("/api/v1/providers")
def provider_status():
    answer_provider = settings.answer_provider
    if answer_provider == "auto":
        answer_provider = "openai" if settings.openai_api_key else "unconfigured"
    answer_model = (
        settings.ollama_model if answer_provider == "ollama"
        else settings.openai_chat_model if answer_provider == "openai"
        else None
    )
    answer_status = "configured"
    if answer_provider == "openai" and not settings.openai_api_key:
        answer_status = "missing_credentials"
    elif answer_provider == "unconfigured":
        answer_status = "no_answer_provider"
    return {
        "embedding": {
            "provider": settings.embedding_provider,
            "model": selected_embedding_model(),
        },
        "answer": {
            "provider": answer_provider,
            "model": answer_model,
            "status": answer_status,
            "connection_checked_on_query": answer_provider == "ollama",
        },
        "reranker": {
            "provider": settings.reranker_provider,
            "model": settings.reranker_model if settings.reranker_provider != "none" else None,
        },
    }

@app.get("/api/v1/documents")
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.id.desc()).all()
    return [{"id": d.id, "filename": d.filename, "page_count": d.page_count,
             "chunk_count": len(d.chunks), "created_at": d.created_at.isoformat()} for d in docs]

@app.post("/api/v1/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), db: Session = Depends(get_db)):
    filename = (file.filename or "document.pdf").replace("\\", "/").split("/")[-1][:255]
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(415, "Only PDF files are accepted")
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB limit")
    try:
        pages = await run_in_threadpool(extract_pages, data)
        chunks = await run_in_threadpool(chunk_pages, pages, settings.chunk_size, settings.chunk_overlap)
    except (IngestionError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    digest = sha256_bytes(data)
    existing = db.query(Document).filter_by(sha256=digest).first()
    if existing:
        return {"id": existing.id, "filename": existing.filename, "page_count": existing.page_count,
                "chunk_count": len(existing.chunks), "duplicate": True}
    doc = Document(filename=filename, sha256=digest, page_count=len(pages))
    try:
        db.add(doc)
        db.flush()
        db.add_all([Chunk(document_id=doc.id, chunk_index=c.chunk_index, page_number=c.page_number, content=c.content) for c in chunks])
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = db.query(Document).filter_by(sha256=digest).first()
        if existing:
            return {"id": existing.id, "filename": existing.filename, "page_count": existing.page_count,
                    "chunk_count": len(existing.chunks), "duplicate": True}
        logger.exception("Document integrity constraint failed during upload")
        raise HTTPException(500, "Document could not be stored") from exc
    except Exception:
        db.rollback()
        logger.exception("Failed to persist uploaded document")
        raise HTTPException(500, "Document could not be stored")
    db.refresh(doc)
    return {"id": doc.id, "filename": doc.filename, "page_count": doc.page_count,
            "chunk_count": len(chunks), "duplicate": False,
            "warning": "No extractable text found; scanned PDFs require OCR." if not chunks else None}

@app.get("/api/v1/documents/{document_id}")
def get_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    return {"id": doc.id, "filename": doc.filename, "page_count": doc.page_count,
            "chunk_count": len(doc.chunks), "chunks": [{"chunk_index": c.chunk_index, "page_number": c.page_number, "text": c.content} for c in doc.chunks]}

@app.delete("/api/v1/documents/{document_id}", status_code=204)
def delete_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    db.delete(doc)
    db.commit()

@app.post("/api/v1/documents/{document_id}/embed")
def embed_document(document_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    chunks = db.query(Chunk).filter_by(document_id=document_id).order_by(Chunk.chunk_index).all()
    if not chunks:
        return {"document_id": document_id, "embedded_chunks": 0}
    try:
        vectors = embed_texts([c.content for c in chunks])
    except EmbeddingConfigurationError as exc:
        logger.warning("Embedding provider configuration unavailable: %s", type(exc).__name__)
        raise HTTPException(503, str(exc)) from exc
    except EmbeddingProviderError as exc:
        logger.exception("Embedding generation failed for document %s", document_id)
        raise HTTPException(502, f"Embedding provider failed: {type(exc).__name__}") from exc
    if not vectors:
        raise HTTPException(503, "No embedding provider is available. Install local extras or configure OPENAI_API_KEY.")
    if len(vectors) != len(chunks):
        raise HTTPException(502, "Embedding provider returned an incomplete result")
    model_id = selected_embedding_model()
    for chunk, vector in zip(chunks, vectors):
        chunk.embedding = {"model": model_id, "vector": vector}
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to persist embeddings for document %s", document_id)
        raise HTTPException(500, "Embeddings could not be stored") from exc
    return {"document_id": document_id, "embedded_chunks": len(vectors or [])}

@app.post("/api/v1/query")
def query_documents(request: QueryRequest, db: Session = Depends(get_db)):
    if request.document_ids is not None and not request.document_ids:
        return {
            "answer": "Select at least one indexed document to search.", "mode": "no-answer",
            "answerability": {"status": "insufficient_evidence", "reason": "empty_document_selection"},
            "sources": [], "candidates": [],
        }
    if request.document_ids:
        found = {row[0] for row in db.query(Document.id).filter(Document.id.in_(request.document_ids)).all()}
        missing = sorted(set(request.document_ids) - found)
        if missing:
            raise HTTPException(404, f"Document IDs not found: {missing}")
    try:
        matches = retrieve(db, request.question, request.top_k, request.document_ids)
    except EmbeddingConfigurationError as exc:
        logger.warning("Query embedding configuration unavailable: %s", type(exc).__name__)
        raise HTTPException(503, str(exc)) from exc
    except EmbeddingProviderError as exc:
        logger.exception("Query embedding provider failed")
        raise HTTPException(502, str(exc)) from exc
    except RerankerConfigurationError as exc:
        logger.warning("Explicit reranker configuration failed: %s", exc)
        raise HTTPException(503, str(exc)) from exc
    except RerankerProviderError as exc:
        logger.exception("Explicit reranker request failed")
        raise HTTPException(502, str(exc)) from exc
    except Exception as exc:
        logger.exception("Retrieval failed")
        raise HTTPException(502, f"Retrieval provider failed: {type(exc).__name__}") from exc
    candidates = []
    for chunk, score in matches:
        doc = db.get(Document, chunk.document_id)
        candidates.append({"document_id": doc.id, "filename": doc.filename,
                           "page_number": chunk.page_number, "chunk_index": chunk.chunk_index,
                           "score": round(float(score), 6), "text": chunk.content})
    try:
        decision = generate_answer(request.question, candidates)
    except AnswerConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except AnswerProviderError as exc:
        logger.warning("Answer provider request failed: %s", type(exc).__name__)
        raise HTTPException(502, str(exc)) from exc
    supporting = [candidates[index - 1] for index in decision.supporting_indices]
    return {
        "answer": decision.answer,
        "mode": decision.mode,
        "answerability": {"status": decision.status, "reason": decision.reason},
        "sources": supporting,
        "candidates": candidates,
    }
