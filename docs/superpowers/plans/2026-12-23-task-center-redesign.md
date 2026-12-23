# Horizon Task Center Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the mixed task dashboard with three paginated active groups and a compact 2-second incremental progress view.

**Architecture:** Add a backend `/api/tasks` adapter that normalizes existing queue, owned media-task, Gopeed, CD2, TMDB, and media-library data into one paginated response. Refactor only the task screen in `App.tsx` to consume that endpoint, poll the current page every two seconds, and replace keyed rows without reloading the screen.

**Tech Stack:** FastAPI, Python async/httpx, React 19, TypeScript, Tailwind CSS, existing local shadcn-style components, lucide-react.

**Spec:** `docs/superpowers/specs/2026-12-23-task-center-redesign-design.md`

## Global Constraints

- Keep only `download`, `upload`, and `failed` task groups.
- Show queued tasks inside download or upload with their queued status.
- Hide completed tasks and do not add persistence for task-center history.
- Each group page contains at most 10 rows.
- Missing-episode information comes from the media-library missing-data path.
- Refresh current task-page data every 2 seconds and update only task-row values.
- Do not add a dependency or deploy from this worktree.

## Review Focus

- Duplicate rows from plugin queue, owned tasks, and CD2 must collapse to one visible task.
- A task with status `done` must be excluded even when it appears in multiple sources.
- Missing media metadata or unavailable Emby must leave the row usable with a fallback title and no fabricated count.
- Pagination must reset when changing groups and must never request more than 10 rows.
- Polling must stop on unmount or logout and must preserve the previous page on transient errors.

### Task 1: Backend task-center API

**Files:**
- Modify: `backend/main.py`
- Test: `backend/test_re0_api.py`

**Interfaces:**
- Produces `GET /api/tasks?group=download|upload|failed&page=1&page_size=10`.
- Returns `{group, page, page_size, total, pages, items}`.
- Each item includes `id`, `tmdb_id`, `media_type`, `title`, `year`, `poster_url`, `season`, `episode`, `status`, `status_label`, `size`, `downloaded`, `transferred`, `total_size`, `speed`, `error`, and optional `missing_count`.

- [ ] Write failing tests for active grouping, done filtering, page size cap, duplicate collapse, and TMDB/Emby metadata fields.
- [ ] Run the focused backend tests and confirm they fail because `/api/tasks` is absent.
- [ ] Implement a backend normalization helper that combines current queue sources, maps statuses into the three groups, filters done, and deduplicates with existing task identity rules.
- [ ] Implement metadata enrichment using `tmdb_id` and existing TMDB helpers, with cached/fallback title data and `get_emby_missing_data` for TV missing counts.
- [ ] Implement the authenticated `/api/tasks` route with page clamping and a maximum page size of 10.
- [ ] Run focused backend tests and confirm they pass.

### Task 2: Task-center React view

**Files:**
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/index.css`

**Interfaces:**
- Consumes `/api/tasks` from Task 1.
- Keeps existing `api()` helper, navigation, notification, and auth behavior.

- [ ] Add the task-center state model for three groups, current page, total pages, loading, and refresh errors.
- [ ] Replace the current task tabs and completed grouping with three compact group tabs and a paginated active-task list.
- [ ] Render TMDB poster, normalized title/year, season/episode, missing count, semantic status, progress, speed, and failure error.
- [ ] Add 2-second polling while the task screen is active and stop the interval when leaving the screen or logging out.
- [ ] Update keyed rows in place so progress values change without replacing the page shell or causing a full-page refresh.
- [ ] Add responsive Linear-density styling using existing Horizon tokens, visible focus states, semantic status labels, tabular numbers, and accessible icon labels.
- [ ] Run the frontend TypeScript/Vite build and confirm it passes.

### Task 3: Cross-layer verification and commit

**Files:**
- No additional production files unless verification exposes a defect.

- [ ] Run all backend tests with `.venv/bin/python -m unittest discover -s backend -p 'test_*.py'`.
- [ ] Run `npm run build` from `frontend`.
- [ ] Run `git diff --check` and inspect the final diff for accidental changes.
- [ ] Commit the implementation with a new commit, without amend and without deployment.
