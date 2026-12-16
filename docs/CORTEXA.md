# Cortexa: Complete Project Overview

This is the one reference for understanding Cortexa: what it is, how it is built, how its parts fit together, how it is secured and operated, how it got here, and where it is going. Read it top to bottom once; afterwards, use the contents to jump to a subsystem.

The [README](../README.md) covers quick start and day-to-day commands. [CONTRIBUTING.md](../CONTRIBUTING.md) covers the contribution workflow.

---

## Contents

1. [What Cortexa is](#1-what-cortexa-is)
2. [System architecture](#2-system-architecture)
3. [Repository layout](#3-repository-layout)
4. [Backend layering and conventions](#4-backend-layering-and-conventions)
5. [Identity, multi-tenancy and RBAC](#5-identity-multi-tenancy-and-rbac)
6. [Data model](#6-data-model)
7. [Agent runtime](#7-agent-runtime)
8. [Agent swarm, tools and language models](#8-agent-swarm-tools-and-language-models)
9. [Knowledge base and RAG](#9-knowledge-base-and-rag)
10. [Integrations, outbox and CRM sync](#10-integrations-outbox-and-crm-sync)
11. [Revenue intelligence](#11-revenue-intelligence)
12. [MCP server](#12-mcp-server)
13. [Security model](#13-security-model)
14. [Web dashboard](#14-web-dashboard)
15. [API surface](#15-api-surface)
16. [Operations](#16-operations)
17. [Testing and quality gates](#17-testing-and-quality-gates)
18. [Development history](#18-development-history)
19. [Known limitations](#19-known-limitations)
20. [Future plans](#20-future-plans)

---

## 1. What Cortexa is

Cortexa is an open-source, multi-tenant sales automation platform run by a swarm of specialised AI agents.

- **Leads arrive** by hand, or through signed inbound webhooks from forms, chat widgets or email.
- **Agents work each lead.** They enrich it, score it (0–100, with evidence for budget, authority, need and timeline), analyse what the prospect wrote, open deals, and draft follow-ups and meeting invites that cite the company's own knowledge base.
- **People stay in control.** Agents only draft. Nothing reaches a customer until a team member approves it in the outbox.
- **Everything is measured.** Revenue dashboards show pipeline, forecast, win rate, funnel, channel activity and agent performance, and an agent writes risks and recommendations.
- **Other AI tools can plug in.** Cortexa is an MCP server, so Claude Desktop, Claude Code, Cursor and other MCP clients can work with an organization's leads, deals, knowledge and agents through a scoped access key (see [section 12](#12-mcp-server)).

It is built for small and mid-sized sales teams that want automation without losing review, and for engineers who want a production-grade reference for durable, auditable, least-privilege AI agents.

**Design principles that run through every part:**

| Principle | Where it shows |
| :--- | :--- |
| Tenant isolation everywhere | Every tenant query takes a mandatory `organization_id` (`TenantRepository`) |
| Agents act only through tools | `ToolExecutor` validates, authorises and records every call |
| Durable, observable work | Agent work is persisted as tasks with an explicit state machine and full history |
| Atomic side effects | An agent's writes commit together with its task transition, or not at all |
| Human approval for outbound contact | Agents can only create `draft` messages |
| Works without a model | Deterministic heuristics run when no LLM is configured, and power the test suite |

---

## 2. System architecture

```mermaid
graph TD
    Browser[Browser] -->|HTTPS| Web[Next.js web app<br/>apps/web]
    Web -->|REST + JWT| API
    MCPClient[MCP clients<br/>Claude Desktop · Claude Code · Cursor] -->|Streamable HTTP + access key| MCP[/mcp endpoint/]
    Senders[Forms · chat · email] -->|signed webhooks| Inbound[/api/v1/inbound/]

    subgraph API [FastAPI API · apps/api]
        Routes[Routes and DTO validation] --> Services[Services and units of work]
        Services --> Repos[Tenant-scoped repositories]
        MCP --> Handlers[MCP handlers] --> Tools
        Inbound --> Services
    end

    Repos --> PG[(PostgreSQL 16 + pgvector)]
    Services -->|enqueue in same transaction| Tasks[(agent_tasks)]
    Services -->|wake| Redis[(Redis 7)]
    Redis --> Worker[Worker · python -m app.worker]
    Worker -->|claim with SKIP LOCKED| Tasks
    Worker --> Agents[Agent swarm]
    Agents --> Tools[Tool registry + executor]
    Agents -->|structured output| LLM[Claude · Groq · heuristics]
    Tools --> PG
    Tools --> RAG[Context builder + vector search]
    Agents --> Outbox[Outbox: human approval]
    Outbox -->|approved| Channels[SMTP · Slack · webhooks · sandbox]
    Services -.->|lead and deal changes| CRM[CRM sync events]
```

**Runtime services** (Docker Compose): `postgres` (PostgreSQL 16 with pgvector), `redis`, `api` (applies migrations on start), `worker` (runs agent tasks) and `web`.

**Request paths:**
- **Browser** → Next.js → REST API with a short-lived JWT.
- **MCP client** → `/mcp` with a long-lived organization access key.
- **External system** → `/api/v1/inbound/{integration_id}` with an HMAC signature.
- **Background work** → `agent_tasks` rows, claimed and executed by the worker.

---

## 3. Repository layout

```
Cortexa/
├── apps/
│   ├── api/                      # FastAPI backend
│   │   ├── alembic/versions/     # 0001–0007 migrations (see section 18)
│   │   ├── app/
│   │   │   ├── agents/           # Agent contract, registry, sales agents, orchestrator, system agents
│   │   │   ├── api/              # Routes and dependencies (auth, tenant context, RBAC)
│   │   │   ├── core/             # Config, database, Redis, logging, security, errors
│   │   │   ├── domain/           # Enums, domain events, task state machine
│   │   │   ├── integrations/     # Webhook signing, channel adapters, CRM outbox
│   │   │   ├── llm/              # Claude, Groq and heuristic providers
│   │   │   ├── mcp/              # MCP tool catalog, handlers, streamable HTTP endpoint
│   │   │   ├── models/           # SQLAlchemy ORM models
│   │   │   ├── rag/              # Chunking, embeddings, vector store, answers, context builder
│   │   │   ├── repositories/     # Tenant-scoped data access
│   │   │   ├── runtime/          # Task runtime, runner, dispatch
│   │   │   ├── schemas/          # Pydantic request/response models
│   │   │   ├── services/         # Business logic and units of work
│   │   │   ├── tools/            # Tool registry, executor and tools
│   │   │   └── worker.py         # python -m app.worker
│   │   └── tests/                # unit, integration, runtime, agents, rag, integrations, api, mcp
│   └── web/                      # Next.js 14 frontend (App Router, TypeScript strict)
│       └── src/
│           ├── app/(app)/        # Authenticated pages (section 14)
│           ├── components/       # agents, charts, effects (glass and liquid), layout, ui
│           └── lib/              # Typed API client, session, hooks, formatting
├── packages/shared/              # Shared constants and schemas (placeholder package)
├── docs/CORTEXA.md               # This document
├── infrastructure/docker/        # Multi-stage Dockerfiles for api/worker and web
├── .github/workflows/ci.yml      # CI: backend-ci, frontend-ci, docker-ci
├── docker-compose.yml            # postgres (pgvector), redis, api, worker, web
└── .env.example                  # Configuration template
```

---

## 4. Backend layering and conventions

### 4.1 Four layers

1. **API layer** (`app/api/`): thin route handlers, Pydantic validation and dependency injection (`TenantContext`, current user, database session). There are no database queries in route handlers.
2. **Service layer** (`app/services/`): business rules, coordination of repositories, transaction boundaries (`async with self.transaction()`), audit events and domain events.
3. **Domain layer** (`app/domain/`, `app/models/`): ORM entities, enums (`UserRole`, `OrgStatus`, `AuditAction`, `TaskStatus`, `LeadStatus`, `DealStage`, `McpScope` and others), domain events and the task state machine.
4. **Repository layer** (`app/repositories/`): `BaseRepository` for generic CRUD and `TenantRepository`, which makes `organization_id` a mandatory argument on every read, list, update and delete.

### 4.2 Transactions

`BaseService.transaction()` defines a unit of work:
- The outermost block commits on success and rolls back on failure, even when earlier reads have already autobegun a transaction.
- Nested blocks, including across services that share the session, run in a SAVEPOINT so they can fail independently.

Example: creating an organization inserts the organization, an OWNER membership and an audit log entry atomically. After commit, an `OrganizationCreatedEvent` is published to the in-process `EventDispatcher`.

### 4.3 Entity conventions

- `BaseEntity`: a UUIDv4 `id` and timezone-aware UTC `created_at` and `updated_at`. The application generates these values, so they're available after a flush without an implicit reload in async code. Database defaults are kept for raw SQL.
- `TenantAwareEntity`: adds `organization_id`, a foreign key to `organizations.id` with `ON DELETE CASCADE`.
- `SoftDeleteMixin`: `is_deleted` and `deleted_at`. Repositories filter soft-deleted rows unless asked for `include_deleted=True`.
- Enum columns are non-native `VARCHAR(32)` values, so adding a state needs no `ALTER TYPE` migration.

**Invariants:**
- Emails and slugs are lowercased and trimmed.
- `(organization_id, user_id)` is unique (`uq_memberships_org_user`).
- An organization always keeps at least one active OWNER.

### 4.4 API conventions

- Single resources are returned as `{"data": {...}, "meta": null}`.
- Collections are returned as `{"data": [...], "pagination": {page, page_size, total_items, total_pages, has_next, has_prev}}`.
- Pagination: `page` ≥ 1; `page_size` from 1 to 100, default 20. Sorting: `sort_by` is validated against model attributes; `order` is `asc` or `desc`.
- Errors use one envelope with a machine-readable `code`.
- Every response carries `X-Request-ID` and `X-Process-Time-Ms`. Logs are structured JSON with correlation IDs.
- Probes: `GET /health` checks liveness. `GET /health/ready` checks PostgreSQL (`SELECT 1`) and Redis (`PING`) concurrently.

---

## 5. Identity, multi-tenancy and RBAC

### 5.1 Identity

- Registration (`POST /api/v1/auth/register`) creates the user. Passwords are hashed with bcrypt and never stored or returned in plaintext. A duplicate email returns 409.
- Login issues an HS256 JWT. The `sub` claim is the user UUID; `exp` and `iat` are enforced, and the lifetime is set by `ACCESS_TOKEN_EXPIRE_MINUTES`.
- Logout revokes the token through a blacklist (Redis-backed, or in memory). A revoked token gets 401.
- Login errors don't reveal whether an email exists.

### 5.2 Tenant isolation: three layers of defence

1. **Route guard (`get_tenant_context`).** It decodes the JWT, verifies an active membership in the target organization, and attaches the caller's role. Non-members get 403.
2. **Services** take an explicit `organization_id` and check ownership before any change.
3. **`TenantRepository`** always adds `WHERE organization_id = :org_id` and verifies ownership before updates.

MCP access keys carry their organization the same way: every MCP call runs inside the key's organization (section 12).

### 5.3 Roles

| Action | OWNER | ADMIN | MEMBER | VIEWER |
| :--- | :---: | :---: | :---: | :---: |
| View workspace, members, leads, deals, tasks, knowledge, outbox, revenue | ✅ | ✅ | ✅ | ✅ |
| Create or edit leads, deals, interactions, knowledge | ✅ | ✅ | ✅ | ❌ |
| Run agents, cancel or retry tasks | ✅ | ✅ | ✅ | ❌ |
| Approve, edit or discard outbound messages | ✅ | ✅ | ✅ | ❌ |
| View the audit trail | ✅ | ✅ | ❌ | ❌ |
| Update organization settings; add, re-role or remove members | ✅ | ✅ | ❌ | ❌ |
| Manage integrations and rotate signing secrets | ✅ | ✅ | ❌ | ❌ |
| Create or revoke MCP access keys | ✅ | ✅ | ❌ | ❌ |
| Delete or archive the organization | ✅ | ❌ | ❌ | ❌ |

In code, `WRITE_ROLES` is OWNER, ADMIN and MEMBER, and `MANAGE_ROLES` is OWNER and ADMIN (`app/api/deps.py`).

---

## 6. Data model

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ MEMBERSHIPS : has
    USERS ||--o{ MEMBERSHIPS : "belongs to"
    ORGANIZATIONS ||--o{ AUDIT_LOGS : records
    ORGANIZATIONS ||--o{ LEADS : owns
    LEADS ||--o{ INTERACTIONS : timeline
    LEADS ||--o{ DEALS : "opportunities"
    LEADS ||--o{ OUTBOUND_MESSAGES : "drafts for"
    ORGANIZATIONS ||--o{ AGENT_TASKS : runs
    AGENT_TASKS ||--o{ AGENT_TASK_EVENTS : history
    AGENT_TASKS ||--o{ AGENT_TASKS : children
    AGENT_TASKS ||--o{ TOOL_INVOCATIONS : calls
    MCP_ACCESS_KEYS ||--o{ TOOL_INVOCATIONS : calls
    ORGANIZATIONS ||--o{ KNOWLEDGE_DOCUMENTS : owns
    KNOWLEDGE_DOCUMENTS ||--o{ KNOWLEDGE_CHUNKS : "split into"
    ORGANIZATIONS ||--o{ INTEGRATIONS : configures
    INTEGRATIONS ||--o{ OUTBOUND_MESSAGES : "delivers"
    ORGANIZATIONS ||--o{ MCP_ACCESS_KEYS : issues
```

| Table | Purpose | Key fields |
| :--- | :--- | :--- |
| `users` | Accounts (soft-deletable) | `email` (unique), `hashed_password`, `full_name`, `is_active`, `is_superuser` |
| `organizations` | Tenants (soft-deletable) | `name`, `slug` (unique), `status` |
| `memberships` | User ↔ organization with role | `role` (owner, admin, member, viewer), `is_active`; unique `(organization_id, user_id)` |
| `audit_logs` | Immutable audit trail | `user_id`, `action`, `resource_type`, `resource_id`, `changes`, `ip_address`, `user_agent` |
| `system_audits` | Platform-level events | `event_type`, `description` |
| `agent_tasks` | A persisted unit of agent work | `agent_type`, `status`, `input`, `output`, `state` (resumable scratch), `attempts`/`max_attempts`, `run_after`, `parent_id`, `subject_type`/`subject_id`, heartbeat |
| `agent_task_events` | Append-only task history | `kind` (transition or log), `from_status`, `to_status`, `message`, `data` |
| `leads` | Prospects (soft-deletable) | contact fields, `status`, `score`, `score_reason`, `attributes` (enrichment, qualification, conversation memory), `last_contacted_at` |
| `interactions` | Lead timeline | `channel`, `direction`, `subject`, `body`, `occurred_at`, `external_id` (inbound idempotency) |
| `tool_invocations` | Every tool call | `task_id` (agent calls) or `mcp_key_id` (MCP calls), `tool_name`, `arguments`, `result`, `status`, `error`, `duration_ms` |
| `deals` | Revenue opportunities (soft-deletable) | `amount`, `currency`, `stage`, `probability`, `expected_close_date`, `closed_at`, `stage_changed_at` |
| `knowledge_documents` | RAG sources (soft-deletable) | `title`, `source`, `content`, `chunk_count`, `metadata` |
| `knowledge_chunks` | Retrievable passages | `document_id`, `position`, `content`, `embedding` (`vector(384)` with an HNSW cosine index on PostgreSQL; JSON on SQLite) |
| `integrations` | Channel connections | `type`, `status`, `config` (secrets masked in the API), `signing_secret`, `event_count`, `last_event_at`, `last_error` |
| `outbound_messages` | Agent drafts and their delivery | `status` (draft → approved → sent or failed, or discarded), `channel`, `to_address`, `approved_by_user_id`, `delivery` |
| `mcp_access_keys` | Keys MCP clients use | `name`, `scope` (read or write), `key_prefix`, `key_hash` (SHA-256, unique), `created_by_user_id`, `last_used_at`, `call_count`, `revoked_at` |

Every table except `users`, `organizations` and `system_audits` belongs to one organization.

---

## 7. Agent runtime

Agent work is stored as `agent_tasks` rows, so it survives restarts, can be retried, and can be fully inspected.

- **State machine** (`app/domain/task_state.py`):
  - The main path is `PENDING → RUNNING → SUCCEEDED | WAITING | FAILED | CANCELLED`.
  - `WAITING → PENDING` happens when all children finish; `FAILED` or `CANCELLED → PENDING` happens on manual retry.
  - Every transition passes `assert_transition` and is recorded as an `agent_task_events` row. Timestamps have microsecond precision, so ordering is exact even within one transaction.
- **Claiming** (`TaskRunner._claim`): on PostgreSQL, candidates are selected with `FOR UPDATE SKIP LOCKED`, then claimed with a guarded `UPDATE … WHERE status = 'pending'`. A task never runs twice, even with concurrent workers.
- **Transactional execution**: an agent's writes commit together with its `SUCCEEDED` or `WAITING` transition. On failure they are rolled back before the retry or failure is recorded.
- **Retries**:
  - Transient errors (`RetryableAgentError`, model unavailability, timeouts, crashes) back off exponentially, `TASK_RETRY_BASE_SECONDS × 2^(attempt-1)`, up to `max_attempts`.
  - `FatalAgentError`, invalid input, refusals and tool errors fail immediately.
  - Every run has a timeout (`TASK_TIMEOUT_SECONDS`).
- **Orchestration**: an agent spawns child tasks and returns `AgentResult.wait()`. When the last child is terminal, the parent is re-queued and continues from its persisted `state`, with a fresh retry budget. Cancelling a task cascades to its children.
- **Crash recovery**: `recover_stale` re-queues `RUNNING` tasks whose heartbeat is older than `TASK_STALE_AFTER_SECONDS`.
- **Dispatch** (`TASK_EXECUTION_MODE`):
  - `worker` (Docker): the dedicated worker, woken through a Redis list, with polling every `WORKER_POLL_SECONDS` as a fallback.
  - `inline` (local development): runs after the HTTP response.
  - `manual` (tests): the test drives a `TaskRunner` itself.

---

## 8. Agent swarm, tools and language models

### 8.1 Agents

Agents (`app/agents/`) are small typed classes. Each has a `name`, a Pydantic `input_model`, its declared `tools`, and `async run(ctx, payload) -> AgentResult`. They are code-orchestrated workflow steps, not free-running loops: each reads through tools, asks the model for a structured result validated by Pydantic, and writes back through tools. Every output records which engine produced it.

| Agent | What it does | Tools |
| :--- | :--- | :--- |
| `lead_pipeline` | Orchestrator: enrichment → qualification → if qualified, a deal plus a follow-up (and, on strong buying signals, a meeting proposal); otherwise nurture. Failures of optional steps become warnings. | `get_lead`, `upsert_deal_for_lead`, `log_interaction` |
| `lead_enrichment` | Infers company, industry, seniority, department and buyer persona from the lead's own fields | `get_lead`, `update_lead` |
| `lead_qualification` | 0–100 BANT score with evidence and a next best action | `get_lead`, `list_interactions`, `update_lead` |
| `conversation_analysis` | Intent, sentiment, urgency, questions and objections; keeps a rolling conversation memory | `get_lead`, `list_interactions`, `update_lead` |
| `follow_up` | Personalised email grounded in the conversation and the knowledge base | `get_lead`, `get_lead_context`, `draft_message` |
| `meeting_scheduler` | Finds business-hour slots in the lead's time zone and drafts an invite | `get_lead`, `find_meeting_slots`, `draft_message` |
| `revenue_insights` | Turns pipeline metrics into highlights, risks and recommendations | `revenue_snapshot` |
| `message_delivery` | System: delivers an approved message through the matching integration | none |
| `crm_sync` | System: pushes lead and deal changes to the CRM as signed events | none |

### 8.2 Tools

Tools (`app/tools/`) are the only way agents, and MCP clients, read or change data. `ToolExecutor`:
- validates arguments against each tool's Pydantic model;
- enforces the agent's allowlist;
- runs the tool inside the caller's organization;
- records every call in `tool_invocations`.

Tool specs are exported in Claude's tool-definition format (`GET /organizations/{id}/tools`).

| Tool | Changes data | Purpose |
| :--- | :---: | :--- |
| `get_lead` | | Lead profile |
| `list_interactions` | | Lead timeline |
| `get_lead_context` | | Budgeted, prompt-ready lead briefing (section 9) |
| `search_knowledge` | | Vector search over the knowledge base |
| `find_meeting_slots` | | Business-hour slots in a time zone |
| `revenue_snapshot` | | Pipeline metrics |
| `update_lead` | ✅ | Change status, score and attributes (status changes queue a CRM sync) |
| `log_interaction` | ✅ | Add to the timeline |
| `upsert_deal_for_lead` | ✅ | Open or update a deal |
| `draft_message` | ✅ | Create a **draft** outbound message (never sends) |

### 8.3 Language models

All providers (`app/llm/`) share one interface, `generate(system, prompt, schema) -> PydanticModel`. `LLM_PROVIDER` selects one; `auto` uses Anthropic credentials if present, then `GROQ_API_KEY`, then heuristics.

- **Claude** (`AnthropicProvider`, default `claude-opus-5-5`): `client.beta.messages.parse` with the Pydantic output format, an explicit effort level (`LLM_EFFORT`) and server-side refusal fallbacks.
- **Groq** (`GroqProvider`, default `openai/gpt-oss-120b`): sends `response_format` with the JSON Schema, falling back to JSON mode for models without schema support. It validates the reply, makes one corrective retry, and maps effort to `reasoning_effort`.
- **Heuristic**: deterministic offline logic. It's fully functional and is what the test suite uses.

A refusal or unusable output falls back to the heuristic, and the output records the fallback. Transient API errors retry the task. When a model is enabled, the lead's profile, messages and retrieved knowledge passages are sent to that provider.

---

## 9. Knowledge base and RAG

- **Ingestion**: documents are split into sentence-aligned, overlapping chunks (`app/rag/chunking.py`) and embedded (`app/rag/embeddings.py`).
- **Embeddings**: the default `HashingEmbedder` is deterministic and offline, using signed feature hashing of unigrams and bigrams. It is lexical: it matches shared words, not meaning. Implement the `Embedder` protocol to use an embedding model; the column dimension is `EMBEDDING_DIM` (384).
- **Vector store** (`app/rag/store.py`): pgvector cosine distance (`<=>`) with an HNSW index on PostgreSQL; exact cosine in Python on SQLite. Always scoped to one organization. Tuned by `RAG_TOP_K` and `RAG_MIN_SCORE`.
- **Grounded answers** (`app/rag/answer.py`): numbered passages go to the model, which must cite them. Without a model, an extractive answer is built from the best-matching sentences.
- **Context builder** (`app/rag/context.py`): a lead briefing within a character budget, in priority order: profile, prior agent insights and conversation memory, recent interactions, retrieved knowledge. Lower-priority sections shrink first. `GET /leads/{id}/context` shows exactly what agents see.

---

## 10. Integrations, outbox and CRM sync

- **Inbound webhooks** (`POST /api/v1/inbound/{integration_id}`):
  - **Signing:** HMAC-SHA256 over `"<timestamp>.<raw body>"`, sent as `X-Cortexa-Timestamp` and `X-Cortexa-Signature: sha256=…` and compared in constant time.
  - **Freshness and retries:** requests older than five minutes (`INBOUND_SIGNATURE_TOLERANCE_SECONDS`) are rejected, and `external_id` makes delivery idempotent.
  - **Processing:** the message is matched to a lead by email (or creates one), logged as an interaction and analysed. New leads enter the pipeline.
  - **Errors:** unknown, disabled and wrongly typed integrations return the same 401 as a bad signature.
- **Outbox with human approval**: agents can only create `draft` messages. Approval queues a `message_delivery` task, which picks the integration (SMTP, Slack, outbound webhook or sandbox), retries transient errors and records permanent failures on the message.
- **CRM sync through a transactional outbox**: lead status and deal changes enqueue `crm_sync` tasks in the same transaction as the change. These deliver signed webhook events with retries, using the inbound signing scheme, so receivers can verify them.
- **Secrets**: signing secrets are shown only on creation and rotation. Secret configuration values (SMTP passwords, webhook URLs) are masked in every API response.

---

## 11. Revenue intelligence

`app/services/revenue_service.py` computes the following:
- **Pipeline:** value by stage, weighted forecast, deals closing within 30 days, stale deals.
- **Results:** win rate, average deal size, average sales cycle.
- **Leads and channels:** the lead funnel and sales-ready rate, and activity per channel.
- **Agents:** success rate and latency for each agent.
- **Approvals:** the outbox backlog.

Marking a deal `won` converts its lead. The `revenue_insights` agent turns these metrics into highlights, risks and recommendations, shown on the Revenue page.

---

## 12. MCP server

Cortexa is a [Model Context Protocol](https://modelcontextprotocol.io) server. Any MCP client (Claude Desktop, Claude Code, Cursor and others) can connect to one organization and use its tools, agents and knowledge.

### 12.1 How it works

- **Endpoint**: `{PUBLIC_API_URL}/mcp`, using Streamable HTTP. It is served by the API process (`app/mcp/server.py`) and switched on by `MCP_ENABLED` (default `true`).
  - The low-level MCP Python SDK `Server` runs through `StreamableHTTPSessionManager` in **stateless JSON** mode: each request is self-contained, so any API replica behind a load balancer can serve it.
  - The session manager's lifecycle is tied to the FastAPI lifespan.
- **Authentication**: `Authorization: Bearer ctx_mcp_…` on every HTTP request.
  - `McpEndpoint` checks the key before the SDK sees the request. A missing, unknown or revoked key gets 401 with `WWW-Authenticate: Bearer`.
  - Because the check happens on every request, revoking a key cuts off a connected client at its next call.
- **Execution** (`app/mcp/handlers.py`): calls go through the same `ToolExecutor` agents use, inside the key's organization, with the key's creator as the acting user.
  - Arguments are validated by each tool's Pydantic model.
  - Failures come back to the client as tool errors (`isError: true`), never as HTTP 500s.
  - A failed call is rolled back, then recorded.
- **Recording**: every call writes a `tool_invocations` row with `mcp_key_id`, and updates the key's `last_used_at` and `call_count`.

### 12.2 Access keys

- **Format:** a key is `ctx_mcp_` followed by 32 random bytes (URL-safe base64). Only a SHA-256 digest (`key_hash`) and the first 12 characters (`key_prefix`, for display) are stored. The full key is returned once, at creation.
- **Who manages them:** owners and admins create and revoke keys. Every member can list them, but never sees the secret.
- **Scope:**
  - `read` keys see and may call only non-mutating tools.
  - `write` keys may also change data and start agents.
  - Mutating tools are hidden from read keys, and refused if a client calls one by name.
- Creating and revoking a key are audited (`mcp_key.created`, `mcp_key.revoked`).

### 12.3 What a client gets

| MCP tool | Key scope | Notes |
| :--- | :---: | :--- |
| `get_lead`, `list_interactions`, `get_lead_context`, `search_knowledge`, `find_meeting_slots`, `revenue_snapshot` | read | The registry's non-mutating tools |
| `get_task` | read | Task status, output, events, child tasks and tool calls |
| `update_lead`, `log_interaction`, `upsert_deal_for_lead`, `draft_message` | write | `draft_message` only drafts; a person approves in the outbox |
| `run_agent` | write | Starts any agent except the system agents `message_delivery` and `crm_sync`; returns a task id to poll with `get_task` |

**Resources:** every knowledge document in the organization (newest 200) is readable as `cortexa://knowledge/{document_id}` (`text/plain`).

Tool definitions are generated from the registry (`app/mcp/catalog.py`), so a new registry tool appears over MCP automatically with the right scope.

### 12.4 Connecting a client

In the web app, open **MCP** and create a key. The one-time dialog shows ready-to-paste setup with the key filled in.

```bash
# Claude Code
claude mcp add --transport http cortexa http://localhost:8000/mcp \
  --header "Authorization: Bearer ctx_mcp_..."
```

```json
// Claude Desktop: claude_desktop_config.json
{
  "mcpServers": {
    "cortexa": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp",
               "--header", "Authorization: Bearer ctx_mcp_..."]
    }
  }
}
```

The REST routes behind the page are under `/api/v1/organizations/{id}/mcp`:
- `GET /keys`
- `POST /keys`
- `POST /keys/{key_id}/revoke`
- `GET /info`, which returns the endpoint, each tool with its scope, and the agents that can be started.

DNS-rebinding (Host/Origin) protection is off, because clients authenticate with a bearer key rather than ambient browser credentials. Serve `/mcp` over HTTPS in production.

---

## 13. Security model

- **Tenant isolation** in three layers (section 5.2). Tests prove that tenant A can't read or change tenant B's records, through REST and through MCP.
- **Authentication:**
  - Users: bcrypt passwords and short-lived HS256 JWTs with revocation.
  - MCP clients: hashed, scoped, revocable access keys.
  - Inbound systems: HMAC signatures with replay protection.
- **Least privilege:**
  - Roles gate every route.
  - Each agent declares its tools, and the executor rejects anything else.
  - MCP key scopes gate mutating tools.
  - System agents can't be started from outside.
- **Human approval gate**: no agent, and no MCP client, can send a message to a customer. They can only draft, and approval is audited.
- **Validated model output**: model results are parsed into Pydantic models (numeric fields clamped) before anything is written. A refusal falls back to deterministic logic rather than writing unvalidated output.
- **No silent failures**: agent writes and their task transition commit atomically. Failures roll back and are recorded with the error.
- **Secrets**:
  - Signing secrets and MCP keys are shown once; MCP keys are stored only as hashes.
  - Integration secrets are masked in API responses.
  - `.env` is never committed.
  - Containers run as non-root.
- **Audit trail**:
  - Business actions are recorded immutably: `user.*`, `organization.*`, `membership.*`, `agent_task.*`, `lead.*`, `deal.*`, `knowledge.*`, `integration.*`, `message.*`, `mcp_key.*`.
  - Every tool call, from an agent or an MCP client, is recorded in `tool_invocations`.
  - Requests carry `X-Request-ID` and the client IP.
- **Data sent to model providers**: lead profile fields, interaction text and retrieved knowledge for the lead being processed. Set `LLM_PROVIDER=heuristic` to keep all processing local.
- **Production checklist**:
  - Change `JWT_SECRET_KEY`.
  - Set `PUBLIC_API_URL` and `ALLOWED_ORIGINS` to your real domains.
  - Serve the API, including `/mcp`, over HTTPS.
  - Use strong database and Redis passwords.

---

## 14. Web dashboard

A Next.js 14 App Router app in strict TypeScript. The look is glassmorphism with liquid effects (aurora blobs, frosted panels, pointer-tracking sheen, wave-filled gauges), built in pure CSS and SVG, and motion respects `prefers-reduced-motion`.

| Group | Page | What it shows |
| :--- | :--- | :--- |
| Sales | **Overview** (`/dashboard`) | System health, team, activity, revenue and agent tiles |
| Sales | **Leads** and lead detail | Search and filters; score gauge, BANT evidence, conversation memory, live agent activity, drafts, timeline, exactly what agents see |
| Sales | **Deals** | Kanban pipeline by stage |
| Sales | **Revenue** | Forecast, win rate, sales cycle, funnel, channels, agent performance, AI insights |
| AI swarm | **Agents** | Agent catalog with tool allowlists; live task log with history, child tasks and tool calls; cancel and retry |
| AI swarm | **Outbox** | Approval queue: edit, approve and send, discard |
| AI swarm | **Knowledge** | Documents and grounded Q&A with citations |
| Workspace | **Integrations** | Inbound webhooks, SMTP, Slack, CRM sync, outbound webhooks, sandbox; one-time secret with a signed `curl` example |
| Workspace | **MCP** | Endpoint, access keys (scope, prefix, last used, calls, revoke), one-time key with Claude Code and Claude Desktop setup, tools by scope |
| Workspace | **Workspaces · Members · Audit Log · System** | Tenants, roles, audit trail, infrastructure probes |

Viewers have read-only access. Members can work leads and approve messages. Admins and owners also manage integrations, members and MCP keys.

---

## 15. API surface

Tenant endpoints live under `/api/v1/organizations/{organization_id}` and require a Bearer JWT from `POST /api/v1/auth/login`. The full interactive reference is at `/docs` (OpenAPI).

| Area | Endpoints |
| :--- | :--- |
| Auth and tenancy | `/auth/register`, `/auth/login`, `/auth/me`, `/auth/logout`, `/organizations`, `…/members`, `…/audit-logs` |
| Agent runtime | `…/agents`, `…/tools`, `…/tasks` (create, list, stats, detail, cancel, retry) |
| CRM | `…/leads` (CRUD, `/interactions`, `/pipeline`, `/context`), `…/deals` |
| Knowledge | `…/knowledge/documents`, `…/knowledge/search`, `…/knowledge/ask`, `…/knowledge/stats` |
| Integrations | `…/integrations` (CRUD, `/rotate-secret`), `…/outbox` (edit, `/approve`, `/discard`) |
| Revenue | `…/revenue/summary`, `…/revenue/insights` |
| MCP access | `…/mcp/keys`, `…/mcp/keys/{id}/revoke`, `…/mcp/info` |
| Inbound (public, signed) | `POST /api/v1/inbound/{integration_id}` |
| MCP (public, access key) | `POST /mcp` |
| Probes | `GET /health`, `GET /health/ready` |

---

## 16. Operations

### 16.1 Running

- **Docker:** `cp .env.example .env && docker compose up --build -d`. The web app is on `:3000`, the API on `:8000` (docs at `/docs`, MCP at `/mcp`), and the API applies migrations on start.
- **Without Docker:** start `postgres` and `redis` with Compose, then run `alembic upgrade head` and `uvicorn app.main:app --reload` in `apps/api`, and `npm run dev` in `apps/web`. Tasks run inline unless `TASK_EXECUTION_MODE=worker`, which also needs `python -m app.worker`.
- `make help` lists shortcuts for setup, tests, linting, formatting, type checks, Docker and migrations.

### 16.2 Configuration

All settings live in `apps/api/app/core/config.py`, with `.env.example` as the template.

| Group | Variables |
| :--- | :--- |
| App | `PROJECT_NAME`, `PROJECT_VERSION`, `ENVIRONMENT`, `DEBUG`, `LOG_LEVEL`, `API_HOST`, `API_PORT`, `ALLOWED_ORIGINS` |
| Auth | `JWT_SECRET_KEY` (**change in production**), `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` |
| Database | `DATABASE_URL`, `DATABASE_SYNC_URL`, `POSTGRES_*` |
| Redis | `REDIS_URL`, `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`, `REDIS_PASSWORD` |
| Agent runtime | `TASK_EXECUTION_MODE`, `TASK_DEFAULT_MAX_ATTEMPTS`, `TASK_TIMEOUT_SECONDS`, `TASK_RETRY_BASE_SECONDS`, `TASK_STALE_AFTER_SECONDS`, `WORKER_POLL_SECONDS` |
| Models | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_EFFORT`, `LLM_MAX_TOKENS`, `ANTHROPIC_API_KEY`, `GROQ_API_KEY`, `GROQ_MODEL` |
| RAG | `EMBEDDING_DIM`, `RAG_TOP_K`, `RAG_MIN_SCORE` |
| Integrations and MCP | `PUBLIC_API_URL` (base for webhook and MCP URLs), `MCP_ENABLED`, `INBOUND_SIGNATURE_TOLERANCE_SECONDS`, `OUTBOUND_HTTP_TIMEOUT_SECONDS` |
| Web | `NEXT_PUBLIC_API_URL` (inlined at web build time) |

### 16.3 Migrations

Alembic, in `apps/api/alembic/versions`:

| Revision | Adds |
| :--- | :--- |
| `0001_initial_system_foundation` | System foundation |
| `0002_core_data_and_domain_layer` | Users, organizations, memberships, audit logs |
| `0003_agent_runtime` | `agent_tasks`, `agent_task_events` |
| `0004_crm_swarm_and_tools` | `leads`, `interactions`, `tool_invocations` |
| `0005_knowledge_rag` | `vector` extension, `knowledge_documents`, `knowledge_chunks` (HNSW) |
| `0006_integrations_revenue` | `integrations`, `outbound_messages`, `deals` |
| `0007_mcp_access_keys` | `mcp_access_keys`, `tool_invocations.mcp_key_id` |

On PostgreSQL, `alembic check` must report no drift between models and migrations.

---

## 17. Testing and quality gates

```bash
pytest                    # backend suite; agents run offline, no API key needed
ruff check . && ruff format --check .
mypy apps/api/app         # strict
cd apps/web && npm run lint && npm run format:check && npm run type-check && npm run build
```

- **What the tests cover:**
  - the task state machine and runner (retries, backoff, timeouts, rollback, orchestration, cancellation, crash recovery, concurrent claiming);
  - tools and least privilege;
  - the Claude and Groq providers, using fake clients;
  - RAG;
  - webhook signatures;
  - MCP keys, scopes, tenant isolation and the HTTP endpoint;
  - end-to-end API flows, including RBAC and tenant isolation.
- **Where they run:** tests use SQLite. The pgvector path and migrations are verified on PostgreSQL with Docker.
- **CI** (`.github/workflows/ci.yml`) runs `backend-ci`, `frontend-ci` and `docker-ci` on every push and pull request.

---

## 18. Development history

Cortexa was built in iterations, each with its own definition of done and tag.

| Iteration | Tag | Delivered |
| :--- | :--- | :--- |
| 1. Engineering foundation | `v0.1.0-foundation` | FastAPI with lifespan, health and readiness probes, structured JSON logging with request IDs, error envelope, Next.js shell, Compose with PostgreSQL and Redis, non-root multi-stage Dockerfiles, CI |
| 2. Identity and tenancy | `v0.2.0-identity` | Registration and login, bcrypt, JWT with revocation, organizations and memberships, RBAC (`require_roles`), audit logging, tenant isolation tests |
| 3. Data and domain layer | `v0.3.0-data-layer` | Four-layer architecture, `BaseRepository` and `TenantRepository`, units of work with savepoints, domain events, pagination and safe sorting, soft delete, owner protection |
| 4. Agent runtime | `v0.4.0-agent-runtime` | Persisted tasks, explicit state machine, `SKIP LOCKED` claiming, transactional execution, backoff retries, timeouts, parent/child orchestration, cancel and retry, stale recovery, dedicated worker |
| 5. Agent swarm and tools | `v0.5.0-agent-swarm` | Leads and interactions, typed tool registry and executor, enrichment, qualification, conversation, follow-up and meeting agents, `lead_pipeline` orchestrator, Claude and Groq providers with heuristic fallback |
| 6. Context and RAG | `v0.6.0-rag` | pgvector, chunking, hashing embeddings, tenant-scoped search, cited answers, budgeted lead context |
| 7. Integrations and revenue | `v0.7.0-integrations-revenue` | Signed inbound webhooks, approved outbox with SMTP/Slack/webhook/sandbox delivery, CRM sync, deals, revenue intelligence and insights agent, full web dashboard |
| 8. MCP server | `v0.8.0-mcp` | `/mcp` Streamable HTTP endpoint, scoped and hashed access keys, tool calls recorded per key, agents and knowledge over MCP, MCP page in the dashboard |

Iterations 4–7 were committed together as `v0.7.0-integrations-revenue`, so the separate `v0.4`–`v0.6` tags don't exist in git.

---

## 19. Known limitations

- **Enrichment** uses only a lead's own fields (title, email domain, company, website). It doesn't look anything up on the web.
- **Embeddings** are lexical by default, matching shared words rather than meaning. A model-backed `Embedder` can be plugged in, after which existing documents need re-embedding.
- **The orchestration playbook** is fixed in code (enrich → qualify → act). The model reasons within steps but doesn't choose the steps.
- **MCP:**
  - Access is by key only; there is no OAuth sign-in yet.
  - There is no per-key rate limiting.
  - The resource list returns the newest 200 documents.
  - Tasks started over MCP are attributed to the user who created the key.

---

## 20. Future plans

### 20.1 Cortexa as an MCP client (planned next)

Today Cortexa *serves* MCP. The next step is to also *consume* it, so Cortexa's own agents can use outside MCP servers: a calendar for real availability, an enrichment provider, a company's internal systems.

Intended shape:
- **Registration:** each organization registers outside MCP servers (URL, credentials kept like integration secrets, a name), on a new tab of the Integrations or MCP page.
- **Tool discovery:** Cortexa lists each server's tools and shows them in the tool registry under a prefix such as `calendar.find_free_time`, so they get the same argument validation, recording and tenant scoping as built-in tools.
- **Per-agent allowlist:** an admin chooses which agents may use which outside tools. Nothing is available by default.
- **Approval rules:** outside tools that change things (send, book, write) can require a person's approval, like the outbox.
- **Resilience:** timeouts, retries and circuit breaking per server, with failures shown on the Agents page.

Open questions to settle first:
- How should credentials work for servers that need per-user OAuth?
- Should outside tools that write anything always need approval?
- How should a model-driven agent choose among a growing list of outside tools without the playbook becoming unpredictable?

### 20.2 Other directions

- **MCP server:** OAuth sign-in for clients, per-key rate limits and expiry, MCP prompts for common sales workflows, and progress notifications for long agent runs.
- **Retrieval:** semantic embeddings through a model-backed `Embedder`.
- **Planning:** model-planned orchestration within guardrails, beyond the fixed playbook.
- **Enrichment:** web enrichment through approved tools (which the MCP client work above would enable).
