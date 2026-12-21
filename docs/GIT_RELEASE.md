# Git initialization and first commit plan

This runbook applies to a writable checkout. The original project workspace could not create Git metadata because that location was read-only; release preparation moved to a separate writable checkout. Check the current Git state before initializing or staging. This document does not configure a remote or publish anything.

## 1. Prepare a writable checkout

Open a writable project copy. If git rev-parse --is-inside-work-tree already succeeds, keep the existing Git metadata and inspect git status; do not create a nested repository. Keep .env outside staged content. .gitignore excludes .env, .env.*, .envrc, local secrets, databases, logs, and agent/editor state while allowing .env.example.

## 2. Initialize only a fresh checkout and review ignored files

Run this only when the writable copy does not already contain Git metadata:

~~~powershell
git init --initial-branch=main
git check-ignore -v .env .envrc logs/api-host.log data/documind.db .streamlit/secrets.toml
git status --short --ignored
~~~

git check-ignore should report every local/private path. .env.example, source files, tests, fictional demo PDFs, the labeled benchmark, and documentation should remain trackable.

## 3. Stage the explicit release allowlist

~~~powershell
git add .gitignore .dockerignore .env.example .streamlit/config.toml
git add README.md VERIFICATION.md DEVLOG.md Dockerfile docker-compose.yml
git add pyproject.toml requirements.txt requirements-lock.txt
git add documind frontend tests scripts demo evaluation
git add docs/GIT_RELEASE.md docs/RELEASE_VALIDATION.md docs/screenshots/README.md
git diff --cached --name-only
git diff --cached --check
git status --short
~~~

Review staged filenames and content. Do not stage .env, data/, logs/, .agents/, .claude/, .codex/, user PDFs, credentials, or private screenshots. Never print the contents of .env.

## 4. Create the local first commit

After owner review and approval of the staged diff:

~~~powershell
git commit -m "Initial commit: DocuMind RAG application"
git status --short
~~~

No remote is configured by this plan. Add a GitHub remote and push only after the repository owner chooses the destination and separately approves publication.
