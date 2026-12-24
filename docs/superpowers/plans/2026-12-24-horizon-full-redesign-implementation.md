# Horizon Full Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild Horizon against the approved requirements, with plugin-derived transfer guardrails, upstream-owned task control, and a media UI verified on bero through one episode reaching Emby.

**Architecture:** Keep React/TypeScript/Tailwind/shadcn-style UI and FastAPI. The browser renders and issues explicit actions only. FastAPI securely adapts TTD/TMDB, Gopeed REST, CD2 read-only status, 115 upload completion, local mount copies, and the persistent per-episode transfer state machine. Upload completion is confirmed from 115 state before local cleanup or success.

**Tech Stack:** React 19, TypeScript, Tailwind CSS 3, existing local shadcn-style components, FastAPI, SQLite, httpx, Gopeed REST, CD2 gRPC read APIs, TTD HTTP API.

**Spec:** `docs/superpowers/specs/2026-12-24-horizon-full-redesign-design.md`; binding product requirements are in workspace-only `REQUIREMENTS.md`.

## Global Constraints

- Do not commit `REQUIREMENTS.md`, `BRIEF*.md`, `ttd-openapi-routes.json`, `.env`, credentials, or runtime data.
- Do not delete or uninstall the TTD plugin before Howard separately confirms a fully verified end-to-end result.
- Preserve existing secrets, the channel SQLite database, and 115/Emby remote content unless an explicit test task identifies a bounded bad item and verifies its replacement.
- Keep 20 GiB free before starting another Gopeed download; stop new downloads below this threshold.
- Do not call CD2 `CopyFile`; copy to `/CloudNAS/TTD/频道`, use CD2 for upload status, and retain the local source until remote upload completion is verified.
- Use the exact media naming form `剧名 (年份) {tmdb-id} SxxExx` before upload.
- Push only the finished commit(s) to GitHub and deploy bero only after local verification.

## Review Focus

- A 4-digit calendar year embedded in `S04E2026` must not create episode 2026; the dated variety filename should resolve to a valid episode only when season, year, and actual file label corroborate.
- Emby unavailable or stale data must not be treated as “all episodes missing” or as permission to trust old queue done rows.
- A duplicate episode arriving through plugin, Horizon, CD2, or a retry must map to one visible owned operation and must not delete a valid local source.
- CD2 task absence must leave an upload pending until 115 mount state confirms completion; stale 115 uploading state must not free the upload slot.
- Gopeed delete/pause/continue actions must be constrained to explicit task IDs, and local file deletion must remain within `/app/Downloads` after confirmation.

### Task 1: Transfer guardrails and stage model

**Files:**
- Modify: `backend/main.py`
- Modify: `backend/channel_db.py` only if durable share-candidate data is required
- Test: `backend/test_re0_api.py`, `backend/test_channel_matching.py`

**Interfaces:**
- `parse_media_episode(title: str) -> tuple[int, int]`
- `parse_resolved_episode_file(file: dict[str, Any]) -> tuple[int, int]`
- `format_media_filename(title, year, tmdb_id, season, episode, extension) -> str`
- `create_media_transfer_task(...)` is the single manual/automatic entry point.

- [ ] First attempt read-only access to `~/workspace/ttd-plugins/quark-to-115` from the available workspace or authorized host. Record exact source version and map every plugin guardrail in REQUIREMENTS §8.1–8.5. If inaccessible, use every written guardrail as the mandatory checklist and record the limitation for final reporting.
- [ ] Add failing tests for blank whitelist, blacklist precedence, short-drama rejection, manual transfer subscription exception, subscribed tmdb_id passthrough, Emby-first missing logic, old done task re-download, and year-vs-episode parsing including `现在就出发 (2026) S04E2026`.
- [ ] Run the focused tests and verify they fail on the existing behavior.
- [ ] Implement file-derived episode parsing, bounded year disambiguation, format naming `{tmdb-id}`, and explicit Emby-unavailable behavior that neither trusts old done queue rows nor assumes all episodes missing.
- [ ] Implement subscription/blacklist/short-drama gates before share resolve. Keep manual transfer as an explicit subscribe-and-transfer path. Ensure failed dead links delete only on clear 404/invalid-share responses.
- [ ] Implement 5-minute per-episode compare-pool handling so same-episode variants retain the largest file, with durable restart-safe selection.
- [ ] Run targeted transfer tests and compare each implemented guardrail with the §8 checklist.

### Task 2: Download/upload lifecycle and TTD handoff

**Files:**
- Modify: `backend/main.py`, `backend/cd2_client.py` only if read-status normalization needs a correction
- Test: `backend/test_re0_api.py`

**Interfaces:**
- Existing Gopeed adapter functions: `resolve_gopeed_quark_share`, `submit_gopeed_resolved_file`, `start_pending_episode_downloads`, `_owned_download_step`.
- Existing upload adapter: `copy_media_task_to_cd2` becomes direct shared-mount copy plus asynchronous 115 completion check, without CD2 CopyFile.
- Upload states remain pending_upload → uploading/cd2_copy → done or failed.

- [ ] Add failing tests for two extensions capped before resolve without touching cookies, exact req passthrough, single-file task payload, max_downloads, 20 GiB reserve, mount copy completion state, 115 uploading marker handling, CD2/115 completion check, and source retention until confirmed.
- [ ] Run focused tests and verify failures occur because of missing/incorrect behavior.
- [ ] Implement `max_file_count >= 2000` for both supported extensions, preserve all other settings, and handle empty resolve IDs for file-level req submissions.
- [ ] Ensure download starts sequentially under max_downloads and reserve checks prevent any start below 20 GiB.
- [ ] On download completion, ffprobe, format `{tmdb-id}`, then direct-copy to the configured CD2 mount path. Keep source local while 115 indicates `**..uploading`.
- [ ] Query CD2 upload list for progress/error and use 115 directory state as completion confirmation. Only then mark done and remove local file and Gopeed task. On recoverable failure retain source and retry state.
- [ ] Implement `reset_media_task_for_redownload` with fresh request metadata, cleared old Gopeed ID, and zeroed progress.
- [ ] Trigger or wait for TTD organize and STRM sync only after confirmed remote upload completion.
- [ ] Run targeted lifecycle tests.

### Task 3: Unified control APIs and task center

**Files:**
- Modify: `backend/main.py`, `backend/test_re0_api.py`

**Interfaces:**
- `GET /api/tasks?group=download|upload|failed&page=1&page_size=10`
- Add authenticated task actions for Gopeed pause, continue, delete, CD2 upload task operations where authorized, retry, failed cleanup, and bulk pause/start/clear-failures.
- Existing `/api/queues`, `/api/cd2/uploads`, `/api/media-tasks` remain only as compatibility feeds where needed.

- [ ] Add failing API tests for group classification precedence, pagination, 2-second UI-readable progress/status fields, per-task pause/continue/delete, batch actions, retry, delete confirmation, CD2 permission denial, and safe local cleanup.
- [ ] Run tests to establish expected RED results.
- [ ] Implement Gopeed adapters using installed REST routes for list, pause, continue, and delete. For deletion use `force=false`, then remove only a validated associated file under `/app/Downloads` after explicit confirmation.
- [ ] Implement upload status from CD2 and 115 confirmation. CD2 task mutation must return a clear permission error when the configured token lacks modify-transfer permission.
- [ ] Ensure failed tasks are excluded from download/upload groups even if their `_kind` or source says upload. Return active failures separately.
- [ ] Implement batch pause/resume over the current active Gopeed task IDs and batch clear only for failed tasks.
- [ ] Run targeted task API tests.

### Task 4: Full React UI and mobile verification

**Files:**
- Modify: `frontend/src/App.tsx`, `frontend/src/index.css`
- Use existing: `frontend/src/components/ui/*`

**Interfaces:**
- Consumes Task 3 APIs through the existing authenticated `api()` helper.
- Four bottom-nav destinations: explore, channels, tasks, settings.

- [ ] Add front-end tests or a deterministic browser smoke script for single-click task-tab selection, exclusive group filtering, failed isolation, pagination reset, and 2-second updates that preserve unchanged row instances.
- [ ] Implement Explore movie/TV/calendar/rankings surfaces, TMDB filters and posters, real-data indicators, and detail/resource tabs.
- [ ] Implement Channels dynamic selector, normalized three-line messages, match/subscribe/ignore/transfer actions, and paging.
- [ ] Implement Settings fixed seven sections with secret write-only behavior and no organize-to-disk settings.
- [ ] Implement Tasks with Gopeed download controls, CD2 upload status, retry/delete controls, explicit confirmation, bulk pause/start/clear-failure actions, 10-row paging and 2-second incremental updates.
- [ ] Run `npm run build` and inspect desktop and 390px screenshots for every page, overflow, focus, and interaction state.

### Task 5: Full verification, end-to-end bero acceptance, and delivery

**Files:**
- Modify production/test files only if verification finds a defect.

- [ ] Run `.venv/bin/python -m unittest discover -s backend -p 'test_*.py'`.
- [ ] Run `npm run build` from `frontend` and `git diff --check`.
- [ ] Push the finished commit(s) to GitHub `main` without amend, deploy bero from the pushed revision, and verify the live bundle/revision.
- [ ] Execute one subscribed real episode from channel item through matching, Gopeed download, ffprobe naming, direct mount copy, 115 completion confirmation, TTD organize, STRM and Emby visibility.
- [ ] Verify: task controls, all three groups, pagination, progress cadence, 20 GiB disk guard, local cleanup only after remote completion, tmdb_id version isolation, and an un-subscribed message creates no task.
- [ ] Verify the 205-file share returns 205 entries before running the requested backfill; do not accept a partial resolve or skip current Emby-missing episodes.
- [ ] Keep the TTD plugin installed and record that Howard confirmation is still needed before uninstall.
