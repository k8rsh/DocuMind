# DocuMind verification

Updated 2026-12-21. This snapshot separates checks executed from provider, deployment, reproducibility, and license decisions that remain outstanding.

## VERIFIED

- Full automated suite: **59 passed** after explicit-reranker propagation changes.
- Python compileall passed for documind, frontend, tests, scripts, and demo. pip check reported no broken requirements.
- The updated live verification script passed API and Streamlit HTTP/AppTest checks, including upload, parsing/chunking, duplicate detection, persistence/deletion, candidate/source separation, and Northstar revenue abstention.
- Offline lexical-only evaluation completed to a temporary output and reproduced BM25 R@1 0.9125, R@5 0.9750, MRR@10 0.9536, and nDCG@5 0.9545. The stored results.json was not overwritten.
- Expanded benchmark labels: **45 fictional passages, nine documents, 50 questions** (40 answerable, 10 non-answerable). The stored evaluation/results.json has all 50 matching query IDs, question text, answerability labels, and relevance labels for dataset v2.0. Its aggregate metrics recompute from stored per-query metrics.
- The stored artifact records embedding model fastembed:sentence-transformers/all-MiniLM-L6-v2, reranker Xenova/ms-marco-MiniLM-L-6-v2, and cross-encoder mode for all 50 questions. This is artifact metadata, not proof of the exact run environment or current default configuration.
- .gitignore and .dockerignore exclude local environment files, secrets, databases, uploads, logs, caches, and local state; .env.example remains trackable.
- The separate writable checkout is initialized on main with exactly the 47-file release allowlist staged. The cached whitespace check passes; no commit or remote is configured as of this snapshot.

## UNVERIFIED

- Live OpenAI embedding, answerability, answer generation, and provider abstention. Mock-provider tests are not live integration results.
- Human contextual entailment of cited claims. Runtime checks source provenance and quote/claim wording; a reviewer must still check context.
- Docker/Compose build and runtime. Docker was unavailable; follow docs/RELEASE_VALIDATION.md before claiming deployment works.
- Clean installation from requirements-lock.txt; the prior clean-install attempt was blocked by package-index DNS failure.
- Reproduction of the full-model results.json run. Its timestamp, exact configuration, dependency-lock digest, model revisions, and execution environment are **unknown**. Its recorded embedding model differs from the current default BAAI/bge-small-en-v1.5. Do not attribute the metrics to current defaults.
- Public-repository license choice and compatibility review. No project license has been selected; PyMuPDF is dual licensed under AGPLv3 or an Artifex commercial license. See README licensing status.
- GitHub remote, first commit, release tag, and publication; none has been created.

## BLOCKED

- A fresh full-model benchmark regeneration is not verified in this environment because the required local model weights/network access were unavailable in the prior run. Preserve the staged artifact and record unknown provenance; use python scripts/evaluate_dataset.py --output evaluation/results.json only when model access is available.
- Docker validation remains blocked until Docker Desktop/Engine and Compose v2 are installed and running. Run docker compose config and the steps in docs/RELEASE_VALIDATION.md.
- Live OpenAI verification remains blocked until an owner-provided API key, API access/quota, and network are available. Keep credentials only in the ignored local .env.

## Repeatable checks

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q documind frontend tests scripts demo
.\.venv\Scripts\python.exe scripts\evaluate_dataset.py --output evaluation\results.json
.\.venv\Scripts\python.exe scripts\evaluate_dataset.py --lexical-only
.\.venv\Scripts\python.exe scripts\verify_live.py
~~~
