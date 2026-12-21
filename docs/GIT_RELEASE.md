# Git workflow and release safety

The public repository is `https://github.com/k8rsh/DocuMind`. Its published `main` branch starts at commit `a8444a8027dfea57fea70b66a3af5e1de89da63c`. Completion work is isolated on `feature/complete-documind`; do not change `main` directly.

## Work locally on the feature branch

From the repository root:

```powershell
git status --short --branch
git switch feature/complete-documind
git diff main...HEAD --stat
```

Keep `.env`, `.env.*` except `.env.example`, databases, uploaded/private PDFs, logs, caches, virtual environments, and screenshots containing private information out of Git. The repository `.gitignore` and `.dockerignore` exclude common local state. Check tracked changes before committing:

```powershell
git status --short --ignored
git diff --check
git diff
```

Keep commits on the feature branch. Do not merge or push until the owner has reviewed the implementation and explicitly approved publication.

## Publish only after approval

After approval, verify the target branch and remote, then push only the feature branch with a normal fast-forward push. Do not force-push. Merge into `main` only after the owner has reviewed the published changes and explicitly approved the merge.
