# DocuMind verification

Updated 2026-12-22. This record describes the completed DocuMind work on `feature/complete-documind`. The provider, evaluation, and deployment changes were committed locally in separate groups; the verification/documentation changes are committed separately. Main remains at `a8444a8027dfea57fea70b66a3af5e1de89da63c`; this work is confined to the feature branch. No merge, tag, or release was created.

## VERIFIED

- **Automated tests:** `102 passed` on Python 3.12.14, using a unique temporary SQLite database and `PYTHONDONTWRITEBYTECODE=1`: `python -m pytest -q -p no:cacheprovider`. The test suite includes mocked provider failures, malformed responses, citation/abstention checks, config, API, and UI checks. It uses no OpenAI credentials.
- **Docker Compose configuration/build:** Docker Desktop Engine 29.10.2 and Compose v5.8.1. `docker compose --env-file .env.example -p documind-v1-final config --quiet` passed; both API/UI images rebuilt from the current source and locked dependencies, then started healthy. Image IDs: API `sha256:caa3804752f2e71a0844390815ca84250d676bdaa24a3e236a36bdb53c056182` (1,368,475,913 bytes); UI `sha256:22faeb3bef3028182bd96c9235bf8e1867db7b6c1c8310c5069975818488b107` (1,368,475,912 bytes). Both image configs specify `appuser`; runtime identity was `uid=10001(appuser)` for both.
- **Docker E2E:** Ran on 2026-12-22 with a dedicated unique `DOCUMIND_DATA_DIR` under the OS temporary directory, ports `127.0.0.1:18000` and `127.0.0.1:18501`, `EMBEDDING_PROVIDER=local`, `ANSWER_PROVIDER=ollama`, `RERANKER_PROVIDER=none`; no OpenAI key. API health returned 200, Streamlit returned 200, provider endpoint reported Ollama `qwen2.5:3b`. The generated `demo/sample_docs/people_guide.pdf` uploaded and parsed into two chunks; duplicate upload returned the existing ID; local embeddings indexed both chunks. A real local-model question returned “The calculated total is 22 weeks. [1]” with one supporting source. The out-of-scope annual-revenue question returned `insufficient_evidence` and zero supporting sources. After API restart, document/chunk state persisted; deletion returned 204 and subsequent read returned 404. Both port mappings were loopback-only. Containers stopped gracefully, the isolated temp directory was removed, and the pre-existing app stack on 8000/8501 was left alone.
- **Local answer evaluation:** A real 10-case run completed with Ollama `qwen2.5:3b`, model digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`, timeout 180s, zero retries. `evaluation/answer-results-ollama.json` records per-case evidence, results, timing, timestamp, and dataset/source hashes. Results: answerability accuracy 0.60; answerable-case accuracy 0.60; exact citation set on answerable cases 0.60; correct expected abstentions 3/5; median latency 16,447.05 ms; p95 33,703.863 ms. This dataset is ten synthetic manually authored smoke cases and this is one model/run. It does not establish general quality or entailment.
- **Dependency consistency and security scan:** `python -m pip check` reported `No broken requirements found` for the available Python environment. Clean Docker images installed the repository lock. `pip-audit 2.10.1 --no-deps -r requirements-lock.txt` completed in a disposable Python 3.12 container and found one known vulnerability: Pillow 13.0.0 / CVE-2026-137940.
- **GitHub Actions CI:** Workflow run [51046565878](https://github.com/k8rsh/DocuMind/actions/runs/51046565878) for commit `da9a6ac0273c31e17f7d2d9c968d4506eef886e4` passed dependency installation, Ruff, compileall, and all `102` tests on Python 3.12.16. No OpenAI credentials were configured.
- **Container/log review:** No application exception occurred in the passing Docker E2E run. Startup logs showed the expected unauthenticated Hugging Face download warning while obtaining the FastEmbed model. No app error was concealed; the initial first-boot UI HTTP probe raced Streamlit startup, then the final check used a readiness poll and passed.
- **Screenshots:** The real running Streamlit interface was visually inspected earlier. No screenshot artifact was saved into the repository; the README slots remain honest placeholders.
- **Git/worktree:** Commits were created only on `feature/complete-documind`. Local `main` and `origin/main` remained at the original `a8444a8027dfea57fea70b66a3af5e1de89da63c`. No merge, tag, release, forced update, or main-branch change occurred. No secrets were used.

## UNVERIFIED

- **Answer quality:** The 10-case answer benchmark is weak (0.60 answerability accuracy and 0.60 exact citations for expected-answerable cases). The model sometimes returns unverified/incorrect citation output even on direct questions. No quality improvement is claimed. Exact quotes/source IDs are checked by runtime code, but contextual entailment needs human review.
- **Full clean-install on Windows:** The existing local Python environment passed `pip check`, and clean Docker images installed the pinned lock. A fresh Windows venv install from PyPI was not repeated because PyPI DNS resolution failed during this session.
- **Live OpenAI embeddings and generation:** No credential was used and no real OpenAI request was made. SDK boundary tests remain mocked.
- **Resource/performance measurements:** The answer evaluation records response latency only; RSS, CPU/GPU utilization, concurrent throughput, and hardware-side model memory were not measured.
- **UI screenshots and browser capture:** No real image files were written to the repository. A user can capture the running UI on Windows after launch using Snipping Tool and save them under `docs/screenshots/`.
- **Project license:** The owner has not selected a project license. The locked PyMuPDF package is dual licensed under AGPLv3 or an Artifex commercial license; compatibility review remains an owner/legal decision.

## BLOCKED

- **Pillow advisory / dependency fix:** The completed lock scan found Pillow 13.0.0 / CVE-2026-137940. GitHub's reviewed advisory lists versions `<=13.0.0` as affected and currently lists no patched version. The advisory describes a conditional availability crash in Pillow ImageMath integer division/modulo on crafted mode-I TIFF input. This app ingests PDFs and does not call that ImageMath operation, but the locked dependency remains in the affected range. No safe version can be pinned until an upstream patched PyPI release is available; do not claim the lock is vulnerability-free. Track: https://github.com/advisories/GHSA-rr9w-vmjp-9cg9.

## Reproducible commands

~~~powershell
# Tests with isolated data
$dbPath = Join-Path $env:TEMP ('documind-tests-' + [guid]::NewGuid().ToString('N') + '.db')
$env:DATABASE_URL = 'sqlite:///' + $dbPath.Replace('\', '/')

$env:PYTHONDONTWRITEBYTECODE = "1"
python -m pytest -q -p no:cacheprovider

# Compile and lint (CI pins Ruff 0.17.8)
python -m compileall -q documind frontend tests scripts demo
python -m pip install "ruff==0.17.8"
python -m ruff check documind frontend scripts tests demo

# Local Ollama evaluation; uses real model calls and writes a measured artifact
$env:ANSWER_PROVIDER = "ollama"
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:OLLAMA_MODEL = "qwen2.5:3b"
python -m scripts.evaluate_answers --output evaluation/answer-results-ollama.json

# Full container verification in a unique temporary location
# Follow docs/RELEASE_VALIDATION.md. It includes cleanup of only the path created by that run.
~~~
