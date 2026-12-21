# External release verification runbook

These checks are not verified in the current environment. Record results only after the commands and UI actions complete successfully. Keep credentials in the local ignored `.env`; never paste or commit them.

## Docker Compose

Prerequisites: Docker Desktop or Docker Engine with the Compose v2 plugin installed and running, plus network access for image and optional model downloads.

From a writable project checkout:

```powershell
docker compose config
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
(Invoke-WebRequest http://127.0.0.1:8501/ -UseBasicParsing).StatusCode
```

Expected checks: `docker compose config` exits successfully; both services show running (the API has a health check); the API health response contains `"status": "ok"`; Streamlit responds with HTTP 200. Both host ports should be bound only to `127.0.0.1` because this app has no authentication. Open `http://127.0.0.1:8501`, upload `demo/sample_docs/incident_playbook.pdf`, ask “What are production's recovery point and recovery time targets?”, inspect the candidate passages, then delete the test document if the API is using a disposable database. Capture container logs and exact results in `VERIFICATION.md`. Stop with `docker compose down` after testing if the containers are not needed.

## Live OpenAI embeddings and answer generation

Prerequisites: an owner-provided OpenAI project key with API access, available quota, billing configured as needed, and network access. Do not provide the key in chat or use a key from a screenshot.

1. In the local ignored `.env`, set `OPENAI_API_KEY` privately and set:

   ```dotenv
   EMBEDDING_PROVIDER=openai
   ANSWER_PROVIDER=openai
   ```

   Keep model names at their configured defaults or set approved model IDs. Do not overwrite an existing `.env` while preparing this test.

2. Restart the API and Streamlit processes so they load the updated settings. Confirm API health and that startup logs contain no provider configuration errors. Do not log or print the key.

3. In the UI, upload a fictional demo PDF, select **Create vectors**, and verify the UI reports the number of embedded passages. A failure or missing vector count is a failed check.

4. Ask a question directly answered by that PDF. Verify the response says the evidence is sufficient, returns at least one supporting `source`, and that each citation resolves to the displayed filename/page and supporting quote. Check the quote in the PDF.

5. Ask an out-of-scope question such as “What was Northstar Learning Lab's annual revenue?” against a PDF that has no revenue facts. Verify an abstention status, `mode=no-answer`, an empty `sources` array, and candidate passages visibly marked as unverified. Also test an ambiguous or contradictory benchmark case.

6. Record provider/model IDs, HTTP status, answerability status, source IDs/pages, and pass/fail results in `VERIFICATION.md`. Do not record a successful provider check based only on app startup or a successful embeddings request. Remove the key from the local test environment when it is no longer needed, without writing it into repository files.
