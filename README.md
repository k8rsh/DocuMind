# DocuMind — RAG Document Assistant

DocuMind is a local-first document question-answering application. It validates and parses PDFs into page-aware chunks, stores them in SQLite, retrieves evidence with BM25 and optional dense embeddings, fuses ranked lists with reciprocal rank fusion (RRF), optionally reranks a bounded candidate pool with a FastEmbed cross-encoder, and answers with validated source quotations and citations.

## Highlights

- PDF signature/type and size checks, page-aware extraction, configurable overlap chunking, SHA-256 duplicate detection, persistent document lifecycle.
- SQLite persistence for documents, chunks, embeddings, and metadata.
- BM25 plus cosine ranking of model-matched vectors, combined through RRF. A genuine FastEmbed cross-encoder reranks candidates; automatic mode falls back to the RRF order if local weights are unavailable.
- OpenAI or local FastEmbed embeddings; OpenAI Responses API or local Ollama answerability decisions and grounded claim generation when configured.
- Search results are candidates, never automatically presented as supporting sources. Only validated citations from an answerable model response appear as supporting evidence. Missing providers, invalid output, or model abstention return a clear no-answer state and keep candidates separate.
- FastAPI/OpenAPI and a Streamlit interface with document browsing, uploads, answer source display, and deletion.
- Automated provider/error tests, labeled retrieval and local answer-generation benchmarks, and an executable HTTP/frontend verification script.

## Quick start

Requires Python 3.12. Run these commands from the project root. The dependency lock is pinned for repeatable installs. The `.env` copy is conditional, so setup will not replace an existing local configuration.

**Windows PowerShell:**

```powershell
py -3.12 -m venv .venv
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
```

**macOS/Linux:**

```bash
python3.12 -m venv .venv
if [ ! -f .env ]; then cp .env.example .env; fi
.venv/bin/python -m pip install -r requirements-lock.txt
```

Open two terminals in the project root and start the backend and frontend separately.

```powershell
# Terminal 1 · Windows PowerShell
.\.venv\Scripts\python.exe -m uvicorn documind.api:app --host 127.0.0.1 --port 8000

# Terminal 2 · Windows PowerShell
.\.venv\Scripts\python.exe -m streamlit run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

```bash
# Terminal 1 · macOS/Linux
.venv/bin/python -m uvicorn documind.api:app --host 127.0.0.1 --port 8000

# Terminal 2 · macOS/Linux
.venv/bin/python -m streamlit run frontend/streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Open [the DocuMind interface](http://127.0.0.1:8501). The API is at [127.0.0.1:8000](http://127.0.0.1:8000), with interactive docs at [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). SQLite data is stored in `data/documind.db` by default.

### Provider configuration

`EMBEDDING_PROVIDER` is `auto`, `openai`, `local`, or `none`. Automatic mode uses OpenAI embeddings when a key exists, otherwise local FastEmbed; if local weights cannot be loaded, it continues in lexical mode. `ANSWER_PROVIDER` is `auto`, `openai`, `ollama`, or `extractive`. Automatic mode uses OpenAI answerability/answer generation when a key exists. Ollama uses the native `/api/chat` structured JSON mode and does not need an OpenAI key. Without an answer provider, DocuMind abstains and shows search matches only as unverified candidates; it does not copy them into an answer or label them supporting evidence. `extractive` retains this safe no-provider behavior. `RERANKER_PROVIDER` is `auto`, `fastembed`, or `none`; automatic mode tries the configured cross-encoder and preserves RRF order if loading fails. Explicit provider modes return a clear configuration/provider error instead of silently pretending the integration worked.

Local FastEmbed weights are fetched on first use from the configured Hugging Face model IDs and cached by FastEmbed. The Windows Docker run was verified with `BAAI/bge-small-en-v1.5`. For Ollama, install/start Ollama, then check `ollama list`. This machine had `qwen2.5:3b` installed (1.9 GB model files; the model digest and actual answer results are recorded in `evaluation/answer-results-ollama.json`). If it is absent, `ollama pull qwen2.5:3b` downloads the model. A rough working-memory estimate is about 2.5–3.5 GB including weights and runtime/KV cache; this is an estimate, not a measured benchmark. The installed 3B model ran on the 15.7 GB RAM Windows machine. Do not pull a larger model without reviewing its disk/RAM needs first.

For the local API, use `ANSWER_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, and `OLLAMA_MODEL=qwen2.5:3b`. Set independent `EMBEDDING_PROVIDER=local` and `RERANKER_PROVIDER=auto` or `none`. For Compose, `OLLAMA_BASE_URL_DOCKER` defaults to `http://host.docker.internal:11434`; keep Ollama listening on the Docker host gateway rather than binding it broadly to LAN interfaces. The adapter uses bounded retries and configured timeouts. OpenAI calls also use configured timeout and retry limits. To use OpenAI, put `OPENAI_API_KEY` in the ignored `.env`; never commit it. API billing can apply.

The exact real-provider verification procedure is in [the release validation runbook](docs/RELEASE_VALIDATION.md); it does not claim live OpenAI checks have passed.

Use **Create embeddings** in the UI or `POST /api/v1/documents/{id}/embed` to index stored chunks. Embedding vectors include their provider/model identity; retrieval only compares vectors created by the currently selected model. BM25 remains available for all documents.

## API reference

Routes use `/api/v1`; FastAPI publishes the complete OpenAPI schema at `/openapi.json` and interactive docs at `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Liveness |
| GET | `/api/v1/providers` | Configured embedding, answer, and reranker model/status (no credentials or service URL) |
| GET | `/api/v1/documents` | List documents |
| POST | `/api/v1/documents` | Upload and parse a PDF (`file` multipart field) |
| GET | `/api/v1/documents/{document_id}` | Read document and chunks |
| DELETE | `/api/v1/documents/{document_id}` | Delete document and dependent chunks |
| POST | `/api/v1/documents/{document_id}/embed` | Create/store vectors |
| POST | `/api/v1/query` | Retrieve and answer a question |

Upload a PDF with multipart field `file`. Query with:

```json
{"question":"How much annual leave is provided?","top_k":5}
```

An optional `document_ids` list restricts retrieval; an empty list searches no documents. The following is a field-layout illustration, not a captured provider result:

```json
{
  "answer": "<answer or abstention message>",
  "mode": "<llm or no-answer>",
  "answerability": {"status": "<answerable | insufficient_evidence | ambiguous | contradictory | unverified>", "reason": "<reason code>"},
  "sources": [],
  "candidates": []
}
```

`sources` contains only passages cited by a validated answer. `candidates` contains retrieval results and is never proof by itself. Citation labels such as `[1]` refer to the supporting-source list. Runtime validation checks source provenance and exact quote/claim wording; it cannot establish contextual entailment mathematically, so review the cited passage. Upload errors include 415 for non-PDF, 413 over the configured size limit, and 400 for malformed or unreadable PDFs. Unknown document IDs return 404; missing explicit-provider configuration returns 503.

See the route table above for document listing, upload, read, delete, and embedding operations. Embedding the same document again replaces each chunk's stored vector for the selected model.

## Evaluation

`evaluation/benchmark.json` contains 45 fictional passages from nine documents and 50 questions: 40 answerable and 10 non-answerable, including insufficient, ambiguous, contradictory, and out-of-scope cases. Cases include paraphrases, near misses, and multi-fact and multi-document questions. Passage-level supporting IDs and expected citation IDs are labeled by hand.

Run the benchmark and save its detailed output:

```powershell
python scripts/evaluate_dataset.py
```

The default run compares BM25, dense cosine retrieval, hybrid BM25+dense RRF, and hybrid RRF plus the configured cross-encoder over identical questions. It reports macro Recall@K, Precision@K, MRR@10, nDCG@K, per-query rankings, and per-case-type metrics in `evaluation/results.json`. It needs the configured local embedding and reranker models; first use requires network access to fetch weights. The run stops if the cross-encoder fails or falls back for any query, so it cannot label an RRF fallback as a cross-encoder result. `--lexical-only` produces an offline BM25-only run and omits dense/RRF/cross-encoder comparisons. The corpus is synthetic, small, and developer-labeled; retrieval metrics do not measure answer correctness or refusal quality. See [citation-review.md](evaluation/citation-review.md) for human review guidance.

### Local answer-generation evaluation

`evaluation/answer-benchmark.json` is a ten-case fictional smoke set covering direct, multi-fact, numeric aggregation, multi-document, ambiguous, incomplete, contradictory, and out-of-scope questions. It scores answerability accuracy, exact expected citation-set accuracy, correct abstentions, and latency; contextual entailment still needs human review. On 2026-12-22, the locally installed Ollama `qwen2.5:3b` (digest in the result artifact) scored **0.60 answerability accuracy**, **0.60 on answerable cases**, and **0.60 exact citation-set accuracy on answerable cases**; it correctly abstained on **3 of 5** expected-abstention cases. Latency was **16,447 ms median / 33,704 ms p95**. This is one small developer-authored run, not a quality or performance claim. See [`answer-results-ollama.json`](evaluation/answer-results-ollama.json) for every case, reason, citation, timestamp, and digest.

To reproduce with the already-installed model, set `ANSWER_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, `OLLAMA_MODEL=qwen2.5:3b`, and a temporary `DATABASE_URL` (or use a dedicated local `.env`), then run:

~~~powershell
.\.venv\Scripts\python.exe -m scripts.evaluate_answers --output evaluation\answer-results-ollama.json
~~~

The script makes real local model calls and replaces the output artifact; it is not an ordinary credential-free unit test. The Docker E2E run also produced a supported “22 weeks” answer with one source citation and correctly abstained on an out-of-scope annual-revenue query. The exact Docker runbook and results are in [VERIFICATION.md](VERIFICATION.md).
### Stored result artifacts and provenance

The historical `evaluation/results.json` reports the v2.0 benchmark: 45 passages, 50 questions, and 40 answerable questions. Its recorded models are `fastembed:sentence-transformers/all-MiniLM-L6-v2` and `Xenova/ms-marco-MiniLM-L-6-v2`, and its aggregates recompute from its per-query metrics. Its run timestamp, exact effective configuration, dependency-lock digest, and model revisions were not recorded and remain unknown. Preserve it as historical data; do not attribute its results to current defaults.

| Method in stored artifact | Recall@1 | Recall@5 | MRR@10 | nDCG@5 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 0.9125 | 0.9750 | 0.9536 | 0.9545 |
| Dense | 0.9125 | 1.0000 | 0.9625 | 0.9693 |
| Hybrid RRF | 0.9375 | 1.0000 | 0.9708 | 0.9752 |
| Hybrid + cross-encoder | 0.9375 | 1.0000 | 0.9708 | 0.9783 |

These historical values must not be presented as measurements of the current default configuration or as independently reproducible.

The new [`results-full-local.json`](evaluation/results-full-local.json) artifact is a fresh measured run from 2026-12-21 18:29:28 UTC on Windows with Python 3.12.14 and the locked dependencies. It used `EMBEDDING_PROVIDER=local`, `fastembed:BAAI/bge-small-en-v1.5`, and `RERANKER_PROVIDER=fastembed` with `Xenova/ms-marco-MiniLM-L-6-v2`; cross-encoder mode completed for all 50 questions. Its benchmark SHA-256 is `9c1d3d4583c1685b5a18802202d08f459e6480744b357ee92eed2d02e0e72748`; its lock SHA-256 is `93f98a89f90caf1dcf72feea1efeed59b05bacdc0ee1cb4f5570e37bde1b8454`.

| Method | Recall@1 | Recall@5 | Precision@5 | MRR@10 | nDCG@5 | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.9125 | 0.9750 | 0.2000 | 0.9536 | 0.9545 | 3.462 | 5.956 |
| Dense | 0.9125 | 1.0000 | 0.2050 | 0.9583 | 0.9670 | 11.356 | 15.159 |
| Hybrid RRF | 0.9375 | 1.0000 | 0.2050 | 0.9675 | 0.9734 | 15.089 | 20.521 |
| Hybrid + cross-encoder | 0.9375 | 1.0000 | 0.2050 | 0.9708 | 0.9783 | 115.820 | 205.212 |

In this single run, the hybrid methods ranked the hand-labeled supporting passages better at these aggregate cutoffs than BM25 alone. The corpus is small and synthetic, so this is a result for this dataset and machine, not a general performance claim. Peak traced Python allocation during ranking was 654,175 bytes; native model and GPU memory is excluded. The latency scope excludes embedding, model startup/download, disk I/O, and process startup.

The completion branch also includes [`results-lexical-only.json`](evaluation/results-lexical-only.json), generated on Windows with Python 3.12.14 using `EMBEDDING_PROVIDER=none` and the checked-in requirements lock. This is a BM25-only result over the same 45 passages and 50 questions: Recall@1 **0.9125**, Recall@5 **0.9750**, Precision@5 **0.2000**, MRR@10 **0.9536**, and nDCG@5 **0.9545**. In the recorded single run, per-query BM25 ranking latency had a **3.744 ms median** and **5.071 ms p95**; peak traced Python allocation during query ranking was **195,295 bytes**. The memory measure excludes native, memory-mapped, and GPU allocations. Ranking latency excludes embedding, model startup/download, disk I/O, and process startup and is a local observation, not a performance guarantee. Its JSON records the UTC run time, Python/platform, dataset SHA-256, and lockfile SHA-256. It does not report dense, RRF, or cross-encoder scores as separate methods.

To regenerate the artifact when the configured model weights are available:

~~~powershell
# Windows PowerShell
.\.venv\Scripts\python.exe scripts\evaluate_dataset.py --output evaluation\results.json

# macOS/Linux
.venv/bin/python scripts/evaluate_dataset.py --output evaluation/results.json

# Offline BM25 baseline with reproducibility metadata
python scripts/evaluate_dataset.py --lexical-only --output evaluation/results-lexical-only.json
~~~

The default full-provider command writes `evaluation/results.json`; the PowerShell command below regenerates `evaluation/results-full-local.json` without overwriting the historical file and restores any existing provider environment values afterward. First use needs Hugging Face access to download model weights. Per-query output includes measured ranking-stage milliseconds; artifacts summarize median and nearest-rank p95 latency. Peak traced Python allocation is reported and excludes native model allocations. The full-model benchmark in `results-full-local.json` was actually run and completed; Docker and OpenAI were not part of that run.

~~~powershell
$previousEmbeddingProvider = $env:EMBEDDING_PROVIDER
$previousRerankerProvider = $env:RERANKER_PROVIDER
try {
    $env:EMBEDDING_PROVIDER = "local"
    $env:RERANKER_PROVIDER = "fastembed"
    & .\.venv\Scripts\python.exe scripts\evaluate_dataset.py --output evaluation\results-full-local.json
    if ($LASTEXITCODE -ne 0) { throw "Full local benchmark failed with exit code $LASTEXITCODE" }
}
finally {
    if ($null -eq $previousEmbeddingProvider) { Remove-Item Env:EMBEDDING_PROVIDER -ErrorAction SilentlyContinue }
    else { $env:EMBEDDING_PROVIDER = $previousEmbeddingProvider }
    if ($null -eq $previousRerankerProvider) { Remove-Item Env:RERANKER_PROVIDER -ErrorAction SilentlyContinue }
    else { $env:RERANKER_PROVIDER = $previousRerankerProvider }
}
~~~

The application does not use reranker scores as an answerability threshold. Retrieval supplies candidates; a configured answer provider makes the answerability decision, and citation validation gates which passages are shown as supporting sources. Without a configured answer provider, the service returns unverified and no answer.

## Verification

~~~powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q documind frontend tests scripts demo
.\.venv\Scripts\python.exe scripts\evaluate_dataset.py --output evaluation\results.json
.\.venv\Scripts\python.exe scripts\evaluate_dataset.py --lexical-only
.\.venv\Scripts\python.exe scripts\verify_live.py

# macOS/Linux
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q documind frontend tests scripts demo
.venv/bin/python scripts/evaluate_dataset.py --output evaluation/results.json
.venv/bin/python scripts/evaluate_dataset.py --lexical-only
.venv/bin/python scripts/verify_live.py
~~~

The full evaluation compares all four methods. `--lexical-only` skips embeddings for an offline check.

The live script starts API and Streamlit child processes, checks real local HTTP requests, uploads/parses/retrieves/deletes PDFs, checks duplicates and invalid uploads, verifies persistence after API restart, and exercises the UI with Streamlit AppTest. It sets deterministic credential-free provider modes and creates its disposable SQLite database in a unique system temporary directory; it does not delete or write a project database. See [VERIFICATION.md](VERIFICATION.md) for evidence and external blocks, and [DEVLOG.md](DEVLOG.md) for the development log.

## Portfolio walkthrough

Generate four fictional sample PDFs with `python demo\create_demo_pdfs.py`, then upload the files from `demo\sample_docs` in the Streamlit sidebar. Try:

- “How often can eligible staff work from home, and whose sign-off is needed?”
- “What are production's recovery point and recovery time targets?”
- “What do the travel and purchasing documents say about receipt timing and purchase approval?”
- “What is the standard annual leave allowance for contractors?” (The guide does not define one; an LLM should abstain. Extractive mode shows passages without claiming a generated answer.)

The PDFs and generator are checked in. See [the reproducible demo walkthrough](demo/README.md) for upload order and example questions. Keep the app local when testing private PDFs.

## Screenshots

The release capture slots below are intentional placeholders. No screenshot is included until a real capture is saved in the indicated path; screenshots must not be replaced with a mock or generated UI image.

| View | Screenshot |
| --- | --- |
| Library and document scope | _Placeholder — `docs/screenshots/library-and-scope.png`_ |
| Cited answer and supporting sources | _Placeholder — `docs/screenshots/cited-answer.png`_ |
| Abstention with retrieved candidates | _Placeholder — `docs/screenshots/abstention-candidates.png`_ |

## Source-control safety

The repository ignores local environment files, databases, uploads, logs, and private editor/agent state while preserving `.env.example`. Never commit API credentials or private PDFs. Development changes belong on a feature branch and must be reviewed before publication.


## Licensing status

No project license has been selected, and no LICENSE file is included. Do not describe this project as open source until the owner chooses terms. Possible directions include a permissive license such as MIT or Apache-2.0, a reciprocal copyleft license such as GPL or AGPL, or retaining all rights with no reuse license; each has different conditions.

The locked pymupdf dependency is dual licensed by Artifex under AGPLv3 or a commercial license. Review compatibility before distributing an application/container or offering the service over a network; obtain the applicable commercial license or select a compatible PDF library if AGPL terms do not fit. See the [PyMuPDF licensing documentation](https://pymupdf.readthedocs.io/en/latest/about.html). No choice is made here.

## Architecture

```mermaid
flowchart TD
  PDF[PDF upload] --> VALIDATE[Size, signature, parse validation]
  VALIDATE --> EXTRACT[Page extraction and overlapping chunks]
  EXTRACT --> DB[(SQLite documents and chunks)]
  DB --> BM25[BM25 lexical ranking]
  DB --> VECTORS[Model-tagged vectors]
  Q[Question] --> EMBED[Configured query embedding]
  EMBED --> DENSE[Cosine dense ranking]
  BM25 --> RRF[Reciprocal rank fusion]
  DENSE --> RRF
  RRF --> CE[Optional FastEmbed cross-encoder]
  CE --> EVIDENCE[Retrieved evidence]
  EVIDENCE --> DECISION[Explicit answerability decision]
  DECISION -->|sufficient and citations validate| LLM[Grounded answer and supporting sources]
  DECISION -->|insufficient, ambiguous, conflicting, or unverified| ABSTAIN[No answer; candidates stay separate]
```

## Docker deployment

With Docker and Compose installed:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build
```

The API is on `127.0.0.1:8000` and UI on `127.0.0.1:8501`; host bindings are loopback-only because the app has no authentication. `./data` persists SQLite. The image pins the dependency lock and runs as a non-root user. API and UI containers have health checks. Docker Compose was built and exercised on Windows with Docker Desktop 29.10.2 / Compose v5.8.1; the tested commands, image IDs, E2E results, and scope are recorded in `VERIFICATION.md`. This was one local configuration, not a production deployment test.

See [the release validation runbook](docs/RELEASE_VALIDATION.md) for exact commands and UI checks.

## Known limits

- Scanned/image-only PDFs need OCR; encrypted or invalid PDFs are rejected.
- First local model use needs network access and model cache space. RRF fallback is lexical-only if embeddings/reranker are unavailable.
- SQLite and in-process vector scans fit a portfolio/single-user deployment, not large concurrent or tenant-isolated workloads.
- Startup creates missing tables with SQLAlchemy `create_all`; there is no schema migration workflow yet. Back up the SQLite database before changing model/schema code.
- There is no authentication or authorization: anyone who can reach the API can list, upload, read, query, embed, and delete documents. Compose binds ports to loopback, which limits network exposure on that host but does not protect against other local users or replace an authenticated gateway. There is no tenant isolation, request rate limiting, or malware scanning; do not expose the service publicly or upload untrusted sensitive files without adding those controls.
- Exact quote provenance does not guarantee that a generated claim is entailed by its quote. The UI presents sources for user review.
- The current dependency lock includes Pillow 13.0.0, which the reviewed GitHub advisory lists as affected by CVE-2026-137940; no patched version is listed yet. The PDF flow does not call the affected ImageMath operation, but this remains a dependency risk. See [VERIFICATION.md](VERIFICATION.md) for status.
