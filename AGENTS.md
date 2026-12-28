# Project workflow

- After completing a code change and its relevant checks, create a Git commit and push it to `origin` automatically.
- Never deploy the project to production. The user handles deployment.
- UI changes go through a branch and pull request, never straight to `main`:
  CI builds the mock-data preview (`VITE_MOCK=1`) and deploys it to
  Cloudflare Pages; merge only after the user confirms on the preview link.
  See `docs/ui-preview.md`.
