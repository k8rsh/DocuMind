# External release verification runbook

Run these checks on the published feature/complete-documind checkout. Record Docker and provider results in VERIFICATION.md against the commit tested. The Docker checks do not require OpenAI credentials.

## Docker Compose deployment verification

Prerequisites: PowerShell 7, Docker Desktop or Docker Engine with Compose v2 installed and running, free local TCP ports 8000 and 8501, and network access for image and local model downloads. On this machine WSL is not installed; for the Docker Desktop WSL 2 backend, an administrator must run wsl --install and restart Windows first. Install Docker Desktop from the [official Windows installation guide](https://docs.docker.com/desktop/setup/install/windows-install/). Start Docker Desktop and verify docker info and docker compose version before proceeding.

This PowerShell workflow uses .env.example only and a uniquely named temporary host data directory. It does not read a potentially credential-bearing .env and does not mount the project data directory.

~~~powershell
$ErrorActionPreference = "Stop"
$env:DOCUMIND_DATA_DIR = Join-Path $env:TEMP ("DocuMind-Docker-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $env:DOCUMIND_DATA_DIR | Out-Null

# Exercise local embeddings; use no LLM or reranker credentials/model.
$env:EMBEDDING_PROVIDER = "local"
$env:ANSWER_PROVIDER = "extractive"
$env:RERANKER_PROVIDER = "none"

$composeArgs = @("--env-file", ".env.example", "-p", "documind-verification")
docker compose @composeArgs config --quiet
docker compose @composeArgs build
docker compose @composeArgs up -d
docker compose @composeArgs ps

$health = Invoke-RestMethod http://127.0.0.1:8000/health
if ($health.status -ne "ok") { throw "API health check failed" }
$uiStatus = (Invoke-WebRequest http://127.0.0.1:8501/ -UseBasicParsing).StatusCode
if ($uiStatus -ne 200) { throw "Streamlit HTTP check failed: $uiStatus" }

$apiPort = (docker compose @composeArgs port api 8000).Trim()
$uiPort = (docker compose @composeArgs port ui 8501).Trim()
if ($apiPort -ne "127.0.0.1:8000") { throw "API is not loopback-bound: $apiPort" }
if ($uiPort -ne "127.0.0.1:8501") { throw "UI is not loopback-bound: $uiPort" }

$apiIdentity = docker compose @composeArgs exec -T api id
$uiIdentity = docker compose @composeArgs exec -T ui id
if ($apiIdentity -notmatch "uid=10001") { throw "API container is not running as uid 10001: $apiIdentity" }
if ($uiIdentity -notmatch "uid=10001") { throw "UI container is not running as uid 10001: $uiIdentity" }

docker compose @composeArgs images
$imageId = (docker compose @composeArgs images -q api | Select-Object -First 1).Trim()
docker image inspect $imageId --format '{{.Id}} {{.Size}} {{.Config.User}}'

$pdfPath = (Resolve-Path "demo/sample_docs/incident_playbook.pdf").Path
$uploaded = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/documents" -Form @{ file = Get-Item $pdfPath }
$documentId = [int]$uploaded.id
if ($uploaded.chunk_count -lt 1) { throw "PDF did not produce chunks" }

$indexed = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/documents/$documentId/embed"
if ($indexed.embedded_chunks -lt 1) { throw "Embedding/indexing failed" }

$body = @{ question = "What are production's recovery point and recovery time targets?"; top_k = 5 } | ConvertTo-Json
$answer = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/query" -ContentType "application/json" -Body $body
if ($answer.candidates.Count -lt 1) { throw "Query returned no retrieval candidates" }

# SQLite and the temporary data mount must preserve the document across API restart.
docker compose @composeArgs restart api
$ready = $false
foreach ($attempt in 1..30) {
    try {
        $health = Invoke-RestMethod http://127.0.0.1:8000/health -TimeoutSec 3
        if ($health.status -eq "ok") { $ready = $true; break }
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) { throw "API did not become healthy after restart" }
$persisted = Invoke-RestMethod "http://127.0.0.1:8000/api/v1/documents/$documentId"
if ($persisted.id -ne $documentId) { throw "Document did not persist across API restart" }
$answerAfterRestart = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/query" -ContentType "application/json" -Body $body
if ($answerAfterRestart.candidates.Count -lt 1) { throw "Post-restart query returned no candidates" }

Invoke-RestMethod -Method Delete -Uri "http://127.0.0.1:8000/api/v1/documents/$documentId" | Out-Null
try {
    Invoke-RestMethod "http://127.0.0.1:8000/api/v1/documents/$documentId"
    throw "Deleted document remained readable"
} catch {
    if ($_.Exception.Response.StatusCode.value__ -ne 404) { throw }
}

docker compose @composeArgs logs --no-color --tail=200
docker compose @composeArgs stop --timeout 10
docker compose @composeArgs logs --no-color --tail=100 api
docker compose @composeArgs ps -a
docker compose @composeArgs down

# Remove only the unique temporary data directory created above.
$dataPath = [IO.Path]::GetFullPath($env:DOCUMIND_DATA_DIR)
$tempRoot = [IO.Path]::GetFullPath($env:TEMP)
$tempRoot = $tempRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $dataPath.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to remove data path outside TEMP: $dataPath"
}
Remove-Item -LiteralPath $dataPath -Recurse -Force
Remove-Item Env:DOCUMIND_DATA_DIR, Env:EMBEDDING_PROVIDER, Env:ANSWER_PROVIDER, Env:RERANKER_PROVIDER
~~~

A full pass requires: Compose config/build/up succeed; API reports status=ok; Streamlit returns HTTP 200; port output is only 127.0.0.1:8000 and 127.0.0.1:8501; both id outputs show uid 10001; embedding returns embedded_chunks greater than zero; query has candidates before and after restart; the document remains readable after API restart and returns 404 after deletion; logs contain no unexpected errors; and stop/down complete. Extractive mode intentionally makes no LLM answer claim. Local FastEmbed weights must download on first use, so a model/network failure blocks the indexing check.

Record exact Docker Desktop/Engine version, Compose version, image ID/size/configured user, command results, HTTP statuses, container identities, persistence/deletion result, relevant logs, shutdown result, and commit SHA in VERIFICATION.md. Do not call Docker verified based only on config or image build.

If a run is interrupted, stop the stack and clean only the temporary path you created:

~~~powershell
docker compose --env-file .env.example -p documind-verification down
~~~

## Live OpenAI embeddings and answer generation

Prerequisites: an owner-provided OpenAI project key with API access, available quota, billing configured as needed, and network access. Do not provide the key in chat or use a key from a screenshot.

The automated suite mocks the OpenAI SDK boundary. It checks embedding request model/input, vector order and shape validation, configured SDK timeout/retry values, the Responses API strict JSON Schema request, missing-key behavior, provider exceptions, and invalid/unsupported answer output. These checks do not make an external request and are not live provider verification.

1. In the local ignored .env, set OPENAI_API_KEY privately and set:

   ~~~dotenv
   EMBEDDING_PROVIDER=openai
   ANSWER_PROVIDER=openai
   ~~~

   Keep model names at their configured defaults or set approved model IDs. Do not overwrite an existing .env while preparing this test.

2. Restart the API and Streamlit processes so they load the updated settings. Confirm API health and that startup logs contain no provider configuration errors. Do not log or print the key.

3. In the UI, upload a fictional demo PDF, select Create vectors, and verify the UI reports the number of embedded passages. A failure or missing vector count is a failed check.

4. Ask a question directly answered by that PDF. Verify the response says the evidence is sufficient, returns at least one supporting source, and that each citation resolves to the displayed filename/page and supporting quote. Check the quote in the PDF.

5. Ask an out-of-scope question such as “What was Northstar Learning Lab's annual revenue?” against a PDF that has no revenue facts. Verify an abstention status, mode=no-answer, an empty sources array, and candidate passages visibly marked as unverified. Also test an ambiguous or contradictory benchmark case.

6. Record provider/model IDs, HTTP status, answerability status, source IDs/pages, and pass/fail results in VERIFICATION.md. Do not record a successful provider check based only on app startup or a successful embeddings request. Remove the key from the local test environment when it is no longer needed, without writing it into repository files.
