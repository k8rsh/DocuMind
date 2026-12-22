# External release verification runbook

Run these checks on the published feature/complete-documind checkout. Record Docker and provider results in VERIFICATION.md against the commit tested. The Docker checks do not require OpenAI credentials.

## Docker Compose deployment verification

Use PowerShell 7, a running Docker Engine with Compose, network access for image/model downloads, and Ollama with the configured local model available. The verification on this Windows machine used Docker Desktop Engine 29.10.2 and Compose v5.8.1. WSL 2 is installed and Docker Desktop is running. On other machines, follow the [official Docker Desktop Windows installation guide](https://docs.docker.com/desktop/setup/install/windows-install/).

This workflow reads `.env.example`, never `.env`, and binds a unique temporary data folder instead of the project `data` folder. It uses ports 18000 and 18501 to avoid the default 8000/8501 ports; change them if occupied. Both mappings remain loopback-only. The UI health check uses `/_stcore/health` and waits for a healthy API.

~~~powershell
$ErrorActionPreference = "Stop"
$docker = Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\resources\bin\docker.exe"
if (-not (Test-Path $docker)) { $docker = (Get-Command docker -ErrorAction Stop).Source }
# Docker Desktop's credential helper is next to docker.exe; include it for this process.
$env:PATH = (Split-Path $docker) + ";" + $env:PATH
$env:DOCUMIND_DATA_DIR = Join-Path $env:TEMP ("DocuMind-Docker-" + [guid]::NewGuid().ToString("N"))
$env:DOCUMIND_API_PORT = "18000"
$env:DOCUMIND_UI_PORT = "18501"
$env:EMBEDDING_PROVIDER = "local"
$env:ANSWER_PROVIDER = "ollama"
$env:RERANKER_PROVIDER = "none"
New-Item -ItemType Directory -Path $env:DOCUMIND_DATA_DIR | Out-Null

$composeArgs = @("--env-file", ".env.example", "-p", "documind-verification")
& $docker compose @composeArgs config --quiet
& $docker compose @composeArgs build
& $docker compose @composeArgs up -d
& $docker compose @composeArgs ps

$apiUrl = "http://127.0.0.1:$env:DOCUMIND_API_PORT"
$uiUrl = "http://127.0.0.1:$env:DOCUMIND_UI_PORT"
$health = Invoke-RestMethod "$apiUrl/health"
if ($health.status -ne "ok") { throw "API health check failed" }
$providers = Invoke-RestMethod "$apiUrl/api/v1/providers"
if ($providers.answer.provider -ne "ollama") { throw "Ollama is not the selected answer provider" }
if ((Invoke-WebRequest "$uiUrl/" -UseBasicParsing).StatusCode -ne 200) { throw "Streamlit HTTP check failed" }

$apiPort = (& $docker compose @composeArgs port api 8000).Trim()
$uiPort = (& $docker compose @composeArgs port ui 8501).Trim()
if ($apiPort -ne "127.0.0.1:$env:DOCUMIND_API_PORT") { throw "API is not loopback-bound: $apiPort" }
if ($uiPort -ne "127.0.0.1:$env:DOCUMIND_UI_PORT") { throw "UI is not loopback-bound: $uiPort" }

$apiIdentity = & $docker compose @composeArgs exec -T api id
$uiIdentity = & $docker compose @composeArgs exec -T ui id
if ($apiIdentity -notmatch "uid=10001" -or $uiIdentity -notmatch "uid=10001") { throw "A service is not non-root" }
$imageId = (& $docker compose @composeArgs images -q api | Select-Object -First 1).Trim()
& $docker image inspect $imageId --format '{{.Id}} {{.Size}} {{.Config.User}}'

$pdfPath = (Resolve-Path "demo/sample_docs/people_guide.pdf").Path
$uploaded = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/documents" -Form @{ file = Get-Item $pdfPath }
$documentId = [int]$uploaded.id
if ($uploaded.chunk_count -lt 1) { throw "PDF did not produce chunks" }
$duplicate = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/documents" -Form @{ file = Get-Item $pdfPath }
if (-not $duplicate.duplicate -or $duplicate.id -ne $documentId) { throw "Duplicate PDF was not detected" }
$indexed = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/documents/$documentId/embed" -TimeoutSec 240
if ($indexed.embedded_chunks -lt 1) { throw "Embedding/indexing failed" }

$body = @{ question = "How many weeks altogether do the two caregiver leave allowances provide?"; top_k = 5; document_ids = @($documentId) } | ConvertTo-Json
$answer = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/query" -ContentType "application/json" -Body $body -TimeoutSec 180
if ($answer.answerability.status -ne "answerable" -or $answer.sources.Count -lt 1 -or $answer.answer -notmatch "22 weeks") { throw "Expected a cited 22-week answer" }
$unsupportedBody = @{ question = "What was Northstar Learning Lab's annual revenue?"; top_k = 5; document_ids = @($documentId) } | ConvertTo-Json
$unsupported = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/query" -ContentType "application/json" -Body $unsupportedBody -TimeoutSec 90
if ($unsupported.answerability.status -ne "insufficient_evidence" -or $unsupported.sources.Count -ne 0) { throw "Unsupported question did not abstain" }

# Data and vectors must survive a container restart.
& $docker compose @composeArgs restart api
$ready = $false
foreach ($attempt in 1..30) {
    try { if ((Invoke-RestMethod "$apiUrl/health" -TimeoutSec 3).status -eq "ok") { $ready = $true; break } }
    catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) { throw "API did not become healthy after restart" }
$persisted = Invoke-RestMethod "$apiUrl/api/v1/documents/$documentId"
if ($persisted.id -ne $documentId -or $persisted.chunk_count -lt 1) { throw "Document did not persist" }
$answerAfterRestart = Invoke-RestMethod -Method Post -Uri "$apiUrl/api/v1/query" -ContentType "application/json" -Body $body -TimeoutSec 180
if ($answerAfterRestart.answerability.status -ne "answerable" -or $answerAfterRestart.sources.Count -lt 1) { throw "Post-restart retrieval/answer failed" }

Invoke-RestMethod -Method Delete -Uri "$apiUrl/api/v1/documents/$documentId" | Out-Null
$deleted = $false
try { Invoke-RestMethod "$apiUrl/api/v1/documents/$documentId" | Out-Null }
catch { $deleted = $_.Exception.Response.StatusCode.value__ -eq 404 }
if (-not $deleted) { throw "Deleted document did not return 404" }

& $docker compose @composeArgs logs --no-color --tail=200
& $docker compose @composeArgs stop --timeout 10
& $docker compose @composeArgs ps -a
& $docker compose @composeArgs down

# Remove only the temporary data folder created above.
$dataPath = [IO.Path]::GetFullPath($env:DOCUMIND_DATA_DIR)
$tempRoot = [IO.Path]::GetFullPath($env:TEMP).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $dataPath.StartsWith($tempRoot, [StringComparison]::OrdinalIgnoreCase)) { throw "Refusing to remove an unexpected path" }
Remove-Item -LiteralPath $dataPath -Recurse -Force
~~~

A full pass requires config/build/up success, HTTP 200 from API and UI, healthy service status, loopback-only ports, uid 10001, PDF parse/chunk/embed, duplicate detection, a cited numeric answer, unsupported-question abstention, answer retrieval after container restart, deletion/404, clean logs and shutdown. If the local model produces an unverified result, record that failure instead of relaxing citation checks. The command uses the Windows host-gateway address for Ollama inside Compose; `OLLAMA_BASE_URL` remains loopback for a locally launched API process.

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
