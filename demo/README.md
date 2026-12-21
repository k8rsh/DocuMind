# DocuMind portfolio demo

## Start

From the project root, generate the four fictional source documents and install/start the app using the commands in the root [README](../README.md):

```powershell
python demo\create_demo_pdfs.py
uvicorn documind.api:app --reload
```

In a second activated terminal, run `streamlit run frontend/streamlit_app.py`, open `http://localhost:8501`, and upload PDFs from `demo\sample_docs`. They each contain two pages, so the library should show page and passage counts after ingestion.

## Questions to demonstrate

1. **Paraphrase:** “How often can eligible staff work from home, and whose sign-off is needed?” Upload People Guide.
2. **Multi-fact:** “What are production's recovery point and recovery time targets?” Upload Incident Playbook.
3. **Multi-document:** Upload Travel Standard and Purchasing Rules, then ask “What do the travel and purchasing documents say about receipt timing and purchase approval?” Inspect citations from both files.
4. **Incomplete evidence:** “What is the standard annual leave allowance for contractors?” The guide explicitly says it does not define a standard. With an answer provider configured, expect an abstention. Without one, DocuMind says it cannot verify an answer and marks retrieved matches as candidates only.

## Reproducible setup and evaluation

Use Python 3.12 and `requirements-lock.txt`. Keep `.env` private; no OpenAI credential is required to inspect local retrieval candidates. The first local embedding/reranker use needs network access to fetch model weights. The retrieval benchmark and its labeled limitations are documented in [evaluation results](../evaluation/results.json) and [verification](../VERIFICATION.md).

## Screenshots

No screenshot files are included yet. Release captures should be made from the running app using only these fictional demo PDFs. See [`docs/screenshots/README.md`](../docs/screenshots/README.md) for the capture list and privacy check. Do not use mock screenshots.
