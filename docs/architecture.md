# Cortexa — Architecture & Engineering Blueprint

This document describes Cortexa's architecture across all seven iterations: the engineering foundation and domain layer (1–3), and the AI agent platform built on top of them (4–7).

---

## 1. High-Level System Architecture

```mermaid
graph TD
    Client[Browser / Client Apps] -->|HTTP / REST| Web[Next.js Frontend (apps/web)]
    Client -->|Direct API / REST| API[FastAPI Backend (apps/api)]
    Web -->|Internal Proxy / Rewrite| API

    subgraph Four-Layer Backend Architecture
        API[API Layer: Route Handlers & DTO Validation]
        Service[Service / Application Layer: Business Logic & Transactions]
        Domain[Domain & Repository Layer: Invariants & Data Access]
        DB[(PostgreSQL 16 Database)]

        API --> Service
        Service --> Domain
        Domain --> DB
    end

    subgraph Infrastructure & Events
        Service -->|Publish Events| Dispatcher[Domain Event Dispatcher]
        Dispatcher -->|Local Subscriptions| AuditService[Audit Logging Service]
        API -->|Async Client / redis.asyncio| Redis[(Redis 7)]
    end

    subgraph Agent Platform [Iterations 4-7]
        Service -->|enqueue in same transaction| Tasks[(agent_tasks)]
        Redis -->|wakeup| Worker[Worker: TaskRunner]
        Worker -->|claim SKIP LOCKED| Tasks
        Worker --> Agents[Agent Swarm]
        Agents --> Tools[Tool Registry]
        Agents -->|structured outputs| Claude[Claude API / heuristics]
        Tools --> DB
        Tools --> RAG[Context builder + pgvector]
        Agents --> Outbox[Outbox: human approval]
        Outbox --> Channels[SMTP / Slack / Webhooks / CRM]
        Inbound[Signed inbound webhooks] --> Service
    end
```

---

## 2. Monorepo Organization

| Directory | Responsibility |
| :--- | :--- |
| `apps/api/` | FastAPI asynchronous backend service, domain models, services, repositories, migrations, and API endpoints. |
| `apps/web/` | Next.js TypeScript application shell, UI components, and real-time connectivity dashboards. |
| `packages/shared/` | Shared TypeScript interfaces, Python data schemas, and domain constants. |
| `infrastructure/docker/` | Production-grade multi-stage Dockerfiles for both services. |
| `docs/` | System architecture (`architecture.md`), data model (`data-model.md`), and security (`security.md`). |
| `.github/workflows/` | CI/CD automation enforcing linting, formatting, type safety, and test suites. |

---

## 3. Backend Subsystem Architecture (`apps/api`)

### 3.1 Four-Layer Separation of Concerns
1. **API Layer (`app/api/`)**:
   - Thin route handlers, request validation via Pydantic schemas, dependency injection (`TenantContext`, `current_user`, `db`), and response serialization.
   - Zero direct database queries in route handlers.
2. **Service Layer (`app/services/`)**:
   - Encapsulates business logic, coordinates repositories, manages transaction boundaries (`async with self.transaction()`), and publishes domain events.
3. **Domain Layer (`app/domain/` & `app/models/`)**:
   - Persistent ORM entities (`User`, `Organization`, `Membership`, `AuditLog`).
   - Domain enums (`UserRole`, `OrgStatus`, `AuditAction`) and domain events (`UserCreatedEvent`, `OrganizationCreatedEvent`, `MembershipCreatedEvent`).
4. **Repository Layer (`app/repositories/`)**:
   - Generic `BaseRepository` and `TenantRepository`.
   - Enforces tenant isolation: `TenantRepository` mandates `organization_id` on all read/write/list operations to prevent cross-tenant data leaks.

### 3.2 Health & Probes
- **`/health` (Liveness)**: Fast HTTP 200 probe confirming process liveness.
- **`/health/ready` (Readiness)**: Active probe concurrently testing downstream dependencies (PostgreSQL `SELECT 1` and Redis `PING`).

---

## 4. Frontend Subsystem Architecture (`apps/web`)

- Built with **Next.js 14+ (App Router)** and **TypeScript** in strict mode.
- Designed with high-performance CSS tokens, responsive glassmorphism aesthetic, and real-time polling to backend probes.
- Standalone multi-stage Docker build producing a minimal footprint production image.

---

## 5. Security & Multi-Tenancy

- Multi-tenant boundary isolation enforced through `TenantContext` route guards and `TenantRepository` query parameterization.
- RBAC roles (`OWNER`, `ADMIN`, `MEMBER`, `VIEWER`) strictly validated on sensitive operations.
- Salted password hashing with `bcrypt` and stateless JWT session authorization.
- Detailed in [docs/security.md](security.md).

---

## 6. Agent Runtime (Iteration 4)

Agent work is persisted as `agent_tasks` rows so it survives restarts, can be retried, and is fully observable.

- **State machine** (`app/domain/task_state.py`): `PENDING → RUNNING → SUCCEEDED | WAITING | FAILED | CANCELLED`, with `WAITING → PENDING` when children finish and `FAILED/CANCELLED → PENDING` on manual retry. Every transition goes through `assert_transition` and is recorded as an `agent_task_events` row (append-only history with microsecond application timestamps, so ordering is exact even within one transaction).
- **Claiming** (`TaskRunner._claim`): candidates are selected with `FOR UPDATE SKIP LOCKED` on PostgreSQL, then claimed with a guarded `UPDATE … WHERE status = 'pending'`; a task can never run twice even under concurrent workers.
- **Transactional execution**: an agent's database writes commit together with its `SUCCEEDED`/`WAITING` transition. On any failure they are rolled back before the retry or failure is recorded.
- **Retries**: transient errors (`RetryableAgentError`, model unavailability, timeouts, crashes) back off exponentially (`TASK_RETRY_BASE_SECONDS × 2^(attempt-1)`) up to `max_attempts`; `FatalAgentError`, refusals, invalid input and tool errors fail immediately. Resuming a parent starts a fresh retry budget for its next step.
- **Orchestration**: agents spawn child tasks and return `AgentResult.wait()`; when the last child is terminal the parent is re-queued and continues from its persisted `state`.
- **Crash recovery**: `recover_stale` re-queues `RUNNING` tasks whose heartbeat is older than `TASK_STALE_AFTER_SECONDS`.
- **Dispatch** (`TASK_EXECUTION_MODE`): `worker` (Docker; `python -m app.worker`, woken through a Redis list with polling fallback), `inline` (local dev; runs after the HTTP response), or `manual` (tests drive a `TaskRunner`).

## 7. Agent Swarm & Tool Registry (Iteration 5)

- **Agents** (`app/agents/`) are small typed classes: `name`, Pydantic `input_model`, declared `tools`, and `async run(ctx, payload) -> AgentResult`. Built-ins: `lead_enrichment`, `lead_qualification` (BANT score with evidence), `conversation_analysis` (intent, sentiment, urgency, questions, objections, long-term memory), `follow_up` (grounded email draft), `meeting_scheduler`, the `lead_pipeline` orchestrator, plus system agents `message_delivery`, `crm_sync`, `revenue_insights`.
- **Orchestrator playbook**: enrichment → qualification → if qualified: open a deal, draft a follow-up and (on strong buying signals) a meeting proposal; otherwise route to nurture. Failures of optional steps become warnings rather than failing the pipeline.
- **Tools** (`app/tools/`) are the only way agents change data. The `ToolExecutor` validates arguments against each tool's Pydantic model, enforces the agent's allowlist, and records every call (`tool_invocations`: arguments, result, error, duration). Tool specs are exported in Claude's tool-definition format (`GET /organizations/{id}/tools`).
- **Model layer** (`app/llm/`): providers share one interface, `generate(system, prompt, schema) -> PydanticModel`, selected by `LLM_PROVIDER` (`auto` = Anthropic credentials, then `GROQ_API_KEY`, then heuristics). `GroqProvider` sends `response_format` with the schema's JSON Schema (falling back to JSON mode for models without schema support), maps effort to `reasoning_effort`, validates the reply and makes one corrective retry. Unusable model output degrades to the heuristic, like a refusal. `AnthropicProvider` calls `client.beta.messages.parse` with `output_format=<Pydantic model>`, an explicit `output_config.effort`, and server-side refusal fallbacks (`fallbacks="default"`). `HeuristicProvider` is selected when no credentials exist (`LLM_PROVIDER=auto`); agents then run deterministic logic. A refusal degrades to the heuristic; transient API errors retry the task. Each output records its `engine`.

## 8. Context Management & RAG (Iteration 6)

- **Ingestion**: documents are split into sentence-aligned, overlapping chunks (`app/rag/chunking.py`) and embedded (`app/rag/embeddings.py`).
- **Embeddings**: the default `HashingEmbedder` is deterministic and offline (signed feature hashing of unigrams and bigrams). It is lexical — it matches shared vocabulary, not meaning. Implement the `Embedder` protocol with an embedding model for semantic retrieval and re-embed documents; the column dimension is `EMBEDDING_DIM` (384).
- **Vector store** (`app/rag/store.py`): pgvector cosine distance (`<=>`) served by an HNSW index on PostgreSQL; exact cosine in Python on SQLite. Always tenant-scoped.
- **Grounded answers** (`app/rag/answer.py`): numbered passages are given to the model, which must cite them; without a model an extractive answer is assembled from the best-matching sentences.
- **Context builder** (`app/rag/context.py`): a prompt-ready lead briefing in priority order — profile, prior agent insights and conversation memory, recent interactions, retrieved knowledge — inside a character budget, so lower-priority sections shrink first. `GET /leads/{id}/context` shows exactly what agents see.

## 9. Integrations & Revenue Intelligence (Iteration 7)

- **Inbound** (`POST /api/v1/inbound/{integration_id}`): HMAC-SHA256 signed (`X-Cortexa-Timestamp`, `X-Cortexa-Signature: sha256=…` over `"<ts>.<body>"`), five-minute replay window, idempotent on `external_id`. A message is matched to (or creates) a lead, logged, analysed, and new leads enter the pipeline.
- **Outbound with human approval**: agents can only create `outbound_messages` in `draft`. Approval queues a `message_delivery` task that resolves an integration (SMTP, Slack, outbound webhook, or sandbox), retries transient errors, and records permanent failures on the message.
- **CRM sync via transactional outbox**: lead status and deal changes enqueue `crm_sync` tasks in the same transaction as the change, delivering signed webhook events with retries.
- **Revenue intelligence** (`app/services/revenue_service.py`): pipeline by stage, weighted forecast, win rate, average deal size and sales cycle, deals closing in 30 days, stale deals, lead funnel and sales-ready rate, channel activity, agent success rates and latency, and the approval backlog. The `revenue_insights` agent turns these into risks and recommendations.
