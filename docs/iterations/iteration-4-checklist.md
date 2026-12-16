# Iteration 4 — Definition of Done: Agent Runtime & Task State Machine

**Git Tag:** `v0.4.0-agent-runtime`

---

## 1. Infrastructure
- [x] Migration `0003_agent_runtime.py` creates `agent_tasks` and `agent_task_events` with claim, subject and history indexes.
- [x] Dedicated `worker` service in Docker Compose (`python -m app.worker`), woken through a Redis list with polling fallback.
- [x] Execution modes: `worker` (Docker), `inline` (local dev), `manual` (tests).

## 2. Architecture & Functionality
- [x] Explicit task state machine (`app/domain/task_state.py`); every transition validated and recorded as an append-only event.
- [x] Atomic claiming: `FOR UPDATE SKIP LOCKED` on PostgreSQL plus a guarded conditional `UPDATE`; no task runs twice.
- [x] Agent writes commit together with the task transition and roll back on failure.
- [x] Exponential-backoff retries bounded by `max_attempts`; fatal errors fail immediately; per-run timeout.
- [x] Parent/child orchestration: `AgentResult.wait()` parks a task in `WAITING`; it resumes with a fresh retry budget once all children are terminal.
- [x] Cancel (cascades to children) and manual retry.
- [x] Stale-worker recovery re-queues `RUNNING` tasks with an expired heartbeat.
- [x] API: agent catalog, tool registry, create / list / filter / detail (events, children, tool calls) / cancel / retry / stats.

## 3. Tests
- [x] State machine rules (`tests/runtime/test_task_state.py`).
- [x] Runner: success, bounded retries, backoff delay, fatal rollback, timeout, fan-out/resume, cancel cascade, manual retry, stale recovery, concurrent runners never double-execute, resumes don't consume the retry budget (`tests/runtime/test_runner.py`).

## 4. Quality
- [x] `pytest`, `ruff check`, `ruff format --check`, `mypy` (strict) all pass.
- [x] Verified on the Docker stack: tasks claimed and executed by the worker container on PostgreSQL.
