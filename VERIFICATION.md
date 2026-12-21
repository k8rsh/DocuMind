# DocuMind verification

Updated 2026-12-21. This snapshot records the published feature branch and separates verified results from unavailable integrations.

## VERIFIED

- Main remains at a8444a8027dfea57fea70b66a3af5e1de89da63c. This work is confined to `feature/complete-documind`; after this verification documentation commit, the branch is pushed with a clean working tree. No merge or release was created.
- Full test suite: **75 passed** locally on Python 3.12.14 with a unique temporary SQLite database. `compileall` passed; Ruff 0.17.8 passed; `pip check` reported no broken requirements.
- GitHub Actions run 50860912304 for commit 000637746ed8974790de111b034f463828a96126 passed locked dependency installation, Ruff, compileall, and all tests. Ruff uses E4/E7/E9/F; the evaluator import-path bootstrap has a scoped E402 exception.
- The final `scripts/verify_live.py` run passed real local API/Streamlit HTTP and AppTest checks: health/OpenAPI, invalid and oversized upload rejection, PDF parsing/chunking, duplicate detection, cross-document retrieval, empty-scope handling, missing-provider status, document persistence after API restart, deletion, and Northstar revenue abstention with candidate/source separation. Its verification database was created and cleaned in a unique system temporary directory.
- Mocked OpenAI tests verify embedding request model/input, vector ordering and malformed-batch rejection, SDK timeout/retry configuration, strict Responses API JSON Schema request shape, missing-key behavior, provider failures, and fail-closed answer/citation validation. No real OpenAI request was made.
- `pip-audit 2.9.0 --requirement requirements-lock.txt` completed against the advisory service and reported **No known vulnerabilities found**. `pip check` also passed.
- Bandit 1.9.4 scanned `documind`, `frontend`, and `scripts` (1,344 lines): no medium or high findings. It reported four low B404/B603 subprocess warnings in `scripts/verify_live.py`; review confirmed the script starts only `sys.executable` with fixed argument lists and does not invoke a shell or accept a command from uploaded/query content.
- Static YAML parsing confirmed the Compose services, loopback port mappings, configurable bind mount, and Dockerfile USER appuser. This validates file structure only.
- Offline BM25 evaluation in `evaluation/results-lexical-only.json` was regenerated on 2026-12-21 at 18:16:41 UTC with Python 3.12.14 / Windows (win32), dataset SHA-256 `9c1d3d4583c1685b5a18802202d08f459e6480744b357ee92eed2d02e0e72748`, and lock SHA-256 `93f98a89f90caf1dcf72feea1efeed59b05bacdc0ee1cb4f5570e37bde1b8454`. BM25 measured Recall@1 0.9125, Recall@5 0.9750, Precision@5 0.2000, MRR@10 0.9536, and nDCG@5 0.9545. In this one measured run, ranking latency was 3.744 ms median / 5.071 ms p95; peak Python-traced ranking allocation was 195,295 bytes (native allocations excluded). These timings are single-run observations and exclude embedding, startup, downloads, and I/O. Full-model `results.json` remains unchanged and has unknown run provenance.
- Expanded benchmark labels: 45 fictional passages, nine documents, 50 questions (40 answerable, 10 non-answerable). Stored results.json labels match the v2.0 benchmark. Its recorded embedding and reranker are artifact metadata; exact run configuration and timestamp are unknown.
- Secret/private-file scan found no credential tokens, personal paths, private data, local databases, uploads, or virtual environments in tracked files. .env, databases, uploads, caches, and local state are ignored; .env.example is intentionally trackable.

## UNVERIFIED

- Live OpenAI embedding, answerability, answer generation, and provider abstention. Mock-provider tests are not live integration results.
- Local FastEmbed model-backed container indexing/query. It requires downloading model weights on first use.
- Human contextual entailment of cited claims. Runtime checks source provenance and quote/claim wording; a reviewer must still inspect context.
- Reproduction of the full-model results.json run. Timestamp, exact configuration, dependency-lock digest, model revisions, and execution environment are unknown. Do not attribute its metrics to current defaults.
- Project licensing choice and compatibility review. No project license has been selected; PyMuPDF is dual licensed under AGPLv3 or an Artifex commercial license.
- Real screenshots remain placeholders; no screenshot is claimed as captured.

## BLOCKED

- Docker is not installed or running in the available Windows environment. In PowerShell, docker --version, docker compose version, and docker info --format '{{.ServerVersion}} {{.OperatingSystem}}' each failed because docker is not recognized. Docker Desktop and CLI were absent from standard all-users and per-user install paths; Get-Service -Name com.docker.service,docker returned no registered services; no Docker Desktop or dockerd process was present. wsl.exe --list --quiet reported that WSL is not installed. Therefore docker compose config, image builds, container startup, and container-level checks could not run. No Docker/Compose version or image ID/size is available. An administrator must install WSL with wsl --install and restart Windows if using the WSL 2 backend; then install/start Docker Desktop (or configure an Engine with Compose v2) and follow docs/RELEASE_VALIDATION.md.
- Live OpenAI verification requires an owner-provided API key, API access/quota, and network. Store it only in the ignored local .env.

## Repeatable checks

~~~powershell
python -m pytest -q
python -m compileall -q documind frontend tests scripts demo
python scripts/evaluate_dataset.py --lexical-only --output evaluation/results-lexical-only.json
python scripts/verify_live.py
~~~

The full-provider benchmark command requires model downloads:

~~~powershell
python scripts/evaluate_dataset.py --output evaluation/results.json
~~~
