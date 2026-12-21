# DocuMind verification

Updated 2026-12-21. This snapshot records the current local feature branch and separates completed checks from external provider and deployment checks.

## VERIFIED

- The published `main` branch remains at `a8444a8027dfea57fea70b66a3af5e1de89da63c`. Current work is on local `feature/complete-documind`; it has not been pushed or merged.
- Full automated suite: **68 passed** in the final review, including regressions for duplicate-hash conflicts raised during SQLAlchemy flush, query-time embedding configuration/provider errors, explicit and automatic reranker failure in benchmark runs, configuration validation, and safe temporary live-test database handling.
- Python source compilation passed using the interpreter's in-memory `compile()` check. `pip check` reported no broken requirements. Ruff is not installed in the available Python environment, so Ruff linting is not verified.
- The live verification script passed API and Streamlit HTTP/AppTest checks, including upload, parsing/chunking, duplicate detection, persistence after API restart, deletion, candidate/source separation, and Northstar revenue abstention.
- Static Compose YAML parsing confirmed both `api` and `ui` services and loopback-only host port mappings. This is not a Docker build/runtime check.
- Offline BM25 evaluation was regenerated to `evaluation/results-lexical-only.json` with provenance. On Python 3.12.14 / Windows (`win32`), dataset SHA-256 `9c1d3d4583c1685b5a18802202d08f459e6480744b357ee92eed2d02e0e72748`, and lock SHA-256 `93f98a89f90caf1dcf72feea1efeed59b05bacdc0ee1cb4f5570e37bde1b8454`, BM25 measured Recall@1 0.9125, Recall@5 0.9750, Precision@5 0.2000, MRR@10 0.9536, and nDCG@5 0.9545. The old `results.json` remains unchanged and retains unknown run provenance.
- Expanded benchmark labels: **45 fictional passages, nine documents, 50 questions** (40 answerable, 10 non-answerable). The stored evaluation/results.json has all 50 matching query IDs, question text, answerability labels, and relevance labels for dataset v2.0. Its aggregate metrics recompute from stored per-query metrics.
- The stored artifact records embedding model fastembed:sentence-transformers/all-MiniLM-L6-v2, reranker Xenova/ms-marco-MiniLM-L-6-v2, and cross-encoder mode for all 50 questions. This is artifact metadata, not proof of the exact run environment or current default configuration.
- .gitignore and .dockerignore exclude local environment files, secrets, databases, uploads, logs, caches, and local state; .env.example remains trackable.
- Source control remains on `feature/complete-documind`; the existing `origin` points to the public project repository. Completion changes are local and have not been pushed or merged.

## UNVERIFIED

- Live OpenAI embedding, answerability, answer generation, and provider abstention. Mock-provider tests are not live integration results.
- Human contextual entailment of cited claims. Runtime checks source provenance and quote/claim wording; a reviewer must still check context.
- Docker/Compose configuration and runtime. Docker CLI is unavailable in this environment; follow docs/RELEASE_VALIDATION.md before claiming deployment works.
- Clean installation from requirements-lock.txt. A new temporary Python 3.12 environment failed to resolve `altair==6.4.0` from pip's configured index. A direct request to `https://pypi.org/simple/altair/` failed with `curl: (6) Could not resolve host: pypi.org`; no clean install is claimed.
- Dependency vulnerability audit. `pip-audit -r requirements-lock.txt --no-deps --disable-pip --timeout 5` could not query PyPI because DNS resolution failed (`[Errno 11001] getaddrinfo failed`); no vulnerability result is claimed.
- Reproduction of the full-model results.json run. Its timestamp, exact configuration, dependency-lock digest, model revisions, and execution environment are **unknown**. Its recorded embedding model differs from the current default BAAI/bge-small-en-v1.5. Do not attribute the metrics to current defaults.
- Public-repository license choice and compatibility review. No project license has been selected; PyMuPDF is dual licensed under AGPLv3 or an Artifex commercial license. See README licensing status.
- Real browser screenshot capture in this run. The repository still contains screenshot placeholders only; no image is claimed as captured. The API/UI servers launched in separate command sessions, but this managed environment timed out when a different session tried their loopback ports, so I could not reach a browser page for a real capture.

## BLOCKED

- A fresh dense/RRF/cross-encoder benchmark regeneration was attempted but blocked while FastEmbed tried to fetch `BAAI/bge-small-en-v1.5`: Hugging Face DNS failed with `[Errno 11001] getaddrinfo failed`. The old `results.json` remains unchanged with unknown provenance. Use `python scripts/evaluate_dataset.py --output evaluation/results.json` only when model weights/network access is available.
- Docker validation remains blocked because `docker` is not recognized in this environment. Run `docker compose config` and the steps in docs/RELEASE_VALIDATION.md on a host with Docker Desktop/Engine and Compose v2.
- Live OpenAI verification remains blocked until an owner-provided API key, API access/quota, and network are available. Keep credentials only in the ignored local .env.

## Repeatable checks

~~~powershell
python -m pytest -q
python -m compileall -q documind frontend tests scripts demo
python scripts/evaluate_dataset.py --output evaluation/results.json
python scripts/evaluate_dataset.py --lexical-only
python scripts/verify_live.py
~~~
