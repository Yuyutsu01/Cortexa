# Cortexa — AI-Native Sales Automation Platform

> **Status:** Iterations 1–8 complete · **License:** MIT

Cortexa is an open-source sales automation platform run by a swarm of specialised AI agents. Leads arrive from forms, chat or email. Agents enrich and score each one, analyse what the prospect wrote, draft grounded follow-ups and meeting invites, and keep your CRM in sync. Your team approves every message before it goes out, and revenue dashboards show where the pipeline stands.

It is a multi-tenant FastAPI + Next.js application with PostgreSQL (pgvector), Redis and a dedicated agent worker. Agents use **Claude** or **Groq**, or deterministic built-in logic when no model is configured. Cortexa is also an **MCP server**: Claude Desktop, Claude Code, Cursor and other MCP clients can connect to a workspace with a scoped access key.

**New here?** Read [docs/CORTEXA.md](docs/CORTEXA.md), the complete overview of how Cortexa works.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Choosing a language model](#choosing-a-language-model)
- [First run walkthrough](#first-run-walkthrough)
- [The agent swarm](#the-agent-swarm)
- [Connecting AI clients (MCP)](#connecting-ai-clients-mcp)
- [Web app](#web-app)
- [API](#api)
- [Configuration](#configuration)
- [Local development without Docker](#local-development-without-docker)
- [Testing & code quality](#testing--code-quality)
- [Repository structure](#repository-structure)
- [Documentation](#documentation)
- [Roadmap & known limitations](#roadmap--known-limitations)

---

## Features

**For the sales team**
- **Lead capture**: create leads by hand or receive them through signed inbound webhooks. New leads are matched by email and deduplicated.
- **Enrichment & qualification**: company, industry, seniority and buyer persona are inferred, then each lead gets a 0–100 score with BANT evidence (budget, authority, need, timeline) and a recommended next action.
- **Conversation understanding**: every inbound message is classified by intent, sentiment and urgency. Questions and objections are extracted, and a rolling conversation memory is kept for each lead.
- **Grounded outreach**: follow-up emails and meeting proposals cite your own knowledge base (pricing, product, security docs), never invented facts.
- **Human approval**: agents only *draft*. Nothing reaches a customer until someone approves it in the outbox.
- **Multi-channel delivery**: send through SMTP email, Slack, outbound webhooks, or a sandbox for testing.
- **CRM sync**: lead and deal changes are pushed to your CRM as signed webhook events, with retries.
- **Use it from your AI tools**: connect Claude Desktop, Claude Code or Cursor over MCP to look up leads, search knowledge, update deals and start agents.
- **Revenue intelligence**: pipeline by stage, weighted forecast, win rate, sales cycle, stale deals, lead funnel, channel activity, agent performance, plus AI-written risks and recommendations.

**For engineers**
- **Durable agent runtime**: persisted tasks, an explicit state machine, exponential-backoff retries, timeouts, parent/child orchestration, crash recovery, and `SKIP LOCKED` claiming by a separate worker.
- **Least-privilege tools**: agents act only through registered tools, which validate their arguments, check the agent's allowlist, and record every call.
- **RAG**: chunking, embeddings, pgvector HNSW search, cited answers, and a budgeted context builder.
- **Multi-tenancy & RBAC**: every query is scoped to an organization. Roles are Owner, Admin, Member and Viewer, and there is an immutable audit trail.
- **MCP server**: Streamable HTTP at `/mcp`, hashed and revocable access keys scoped read-only or read-write, every call recorded.
- **Quality bar**: 127 backend tests, strict mypy, Ruff, ESLint, Prettier and CI, with migrations checked against the models.

---

## How it works

```mermaid
flowchart LR
    In[Signed inbound webhook<br/>or manual lead] --> API[FastAPI]
    API -->|queue task in same transaction| Q[(agent_tasks)]
    Q --> W[Worker]
    W --> P[Lead pipeline<br/>orchestrator]
    P --> E[Enrichment] --> QL[Qualification]
    QL -->|qualified| D[Deal + follow-up<br/>+ meeting drafts]
    QL -->|not yet| N[Nurture]
    D --> O[Outbox<br/>human approval]
    O -->|approved| C[SMTP · Slack · Webhook · Sandbox]
    API -.->|lead/deal changes| CRM[CRM sync]
    E & QL & D -.-> LLM[Claude / Groq / heuristics]
    D -.-> KB[Knowledge base<br/>pgvector]
```

Agents are typed, code-orchestrated workflow steps rather than free-running loops. Each one reads data through tools, asks the language model for a **structured result validated by Pydantic**, and writes its conclusions back through tools. An agent's writes commit atomically with its task status, so a failure leaves no half-applied changes. Every output records which engine produced it.

---

## Quick start

Requires Docker with Compose.

```bash
git clone https://github.com/Yuyutsu01/Cortexa.git
cd Cortexa
cp .env.example .env

# Optional: give the agents a language model (see the next section)
#   echo "GROQ_API_KEY=gsk_..." >> .env      # Groq
#   ant auth login                           # Claude (or set ANTHROPIC_API_KEY)

docker compose up --build -d
```

This starts five services: `postgres` (PostgreSQL 16 + pgvector), `redis`, `api` (applies migrations on start), `worker` (runs agent tasks) and `web`.

| URL | What |
| :--- | :--- |
| [http://localhost:3000](http://localhost:3000) | Web app |
| [http://localhost:8000/docs](http://localhost:8000/docs) | Interactive API docs (OpenAPI) |
| [http://localhost:8000/health/ready](http://localhost:8000/health/ready) | Readiness of PostgreSQL and Redis |

Stop with `docker compose down`; add `-v` to also delete the database volume.

---

## Choosing a language model

Set `LLM_PROVIDER` in `.env`. With the default `auto`, Cortexa uses Claude if Anthropic credentials exist, otherwise Groq if `GROQ_API_KEY` is set, otherwise the built-in heuristics.

| Provider | Configure | Default model | Notes |
| :--- | :--- | :--- | :--- |
| **Claude** | `ant auth login`, or `ANTHROPIC_API_KEY` | `claude-opus-5-5` (`LLM_MODEL`) | Structured outputs; server-side refusal fallbacks |
| **Groq** | `GROQ_API_KEY` ([get a key](https://console.groq.com/keys)) | `openai/gpt-oss-120b` (`GROQ_MODEL`) | JSON Schema output (JSON mode for models without schema support), validated with one corrective retry |
| **Heuristic** | nothing | — | Deterministic, offline rules. Fully functional, and used by the test suite |

`LLM_EFFORT` (`low`, `medium`, `high`) trades depth for speed and cost. If the model declines a request or returns unusable output, that step falls back to the heuristic, and the output records the fallback. Network or rate-limit errors are retried. When a model is enabled, the lead's profile, messages and the retrieved knowledge passages are sent to that provider.

---

## First run walkthrough

1. **Register** at [localhost:3000](http://localhost:3000) and **create a workspace**.
2. **Knowledge** → *Add document*: paste your pricing or product facts. Agents cite these in outreach.
3. **Integrations** → add a **Sandbox** (records messages without sending them). Add an **Inbound webhook** to capture leads automatically; its dialog shows a ready-to-run signed `curl` example.
4. **Leads** → *New lead*, leave **Run the AI pipeline** ticked. On the lead page you'll see the agents work live: enrichment, a score with BANT evidence, a deal, and draft emails.
5. **Outbox** → review, edit, then **Approve & send**. The lead moves to *Contacted* and the sent email appears on its timeline.
6. **Revenue** → pipeline, forecast and funnel; click **Generate insights** for an AI summary of risks and next actions.

---

## The agent swarm

| Agent | What it does | Tools it may use |
| :--- | :--- | :--- |
| `lead_pipeline` | Orchestrator: enrichment → qualification → deal + follow-up (+ meeting) or nurture | `get_lead`, `upsert_deal_for_lead`, `log_interaction` |
| `lead_enrichment` | Infers company, industry, seniority, department and persona from the profile | `get_lead`, `update_lead` |
| `lead_qualification` | 0–100 BANT score with evidence and a next best action | `get_lead`, `list_interactions`, `update_lead` |
| `conversation_analysis` | Intent, sentiment, urgency, questions and objections; maintains conversation memory | `get_lead`, `list_interactions`, `update_lead` |
| `follow_up` | Personalised email grounded in the conversation and the knowledge base | `get_lead`, `get_lead_context`, `draft_message` |
| `meeting_scheduler` | Finds business-hour slots and drafts an invite | `get_lead`, `find_meeting_slots`, `draft_message` |
| `revenue_insights` | Turns pipeline metrics into highlights, risks and recommendations | `revenue_snapshot` |
| `message_delivery` | System: delivers an approved message through the matching integration | — |
| `crm_sync` | System: pushes lead and deal changes to the CRM as signed events | — |

Each task records its full history (state transitions, logs, child tasks and tool calls), visible on the **Agents** page and through `GET /tasks/{id}`.

---

## Connecting AI clients (MCP)

Cortexa is a [Model Context Protocol](https://modelcontextprotocol.io) server. Claude Desktop, Claude Code, Cursor and any other MCP client can connect to one workspace and work with its leads, deals, knowledge base and agents, for example: *"Find Dana at Initech, summarise her conversation so far, and run the qualification agent on her."*

| | |
| :--- | :--- |
| **Endpoint** | `http://localhost:8000/mcp` (`{PUBLIC_API_URL}/mcp`), Streamable HTTP |
| **Authentication** | `Authorization: Bearer ctx_mcp_…` (a workspace access key) |
| **Served by** | The API process; no extra service. Turn off with `MCP_ENABLED=false` |

### 1. Create an access key

In the web app, open **MCP** (under *Workspace*) and click **New key**. Only Owners and Admins can create and revoke keys; every member can see the list.

| Access | What the client can do |
| :--- | :--- |
| **Read-only** | Look up leads, interactions and agent tasks, search the knowledge base, find meeting slots, read revenue figures |
| **Read-write** | All of the above, plus update leads, log interactions, open or update deals, draft messages and start agents |

The full key is shown **once**. Cortexa stores only a SHA-256 hash of it and shows its first characters (`ctx_mcp_ab12…`) afterwards.

### 2. Connect your client

The key dialog shows these snippets with your endpoint and key already filled in.

**Claude Code**

```bash
claude mcp add --transport http cortexa http://localhost:8000/mcp \
  --header "Authorization: Bearer ctx_mcp_..."
```

**Claude Desktop**: add this to `claude_desktop_config.json` (*Settings → Developer → Edit Config*), then restart Claude Desktop:

```json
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

**Other clients**: point any Streamable HTTP MCP client at the endpoint and send the `Authorization` header on every request.

### 3. What the client gets

| Tool | Access | What it does |
| :--- | :---: | :--- |
| `get_lead` | read | A lead's profile, status, score and enrichment |
| `list_interactions` | read | The lead's timeline |
| `get_lead_context` | read | The same briefing Cortexa's agents see: profile, insights, memory, interactions, knowledge |
| `search_knowledge` | read | Search the workspace knowledge base |
| `find_meeting_slots` | read | Business-hour slots in a time zone |
| `revenue_snapshot` | read | Pipeline, forecast and win-rate figures |
| `get_task` | read | An agent task's status, result, history and tool calls |
| `update_lead` | write | Change a lead's status, score or attributes |
| `log_interaction` | write | Add a call, note or message to a lead's timeline |
| `upsert_deal_for_lead` | write | Open or update a deal |
| `draft_message` | write | Draft an email or message; it waits in the **Outbox** for approval |
| `run_agent` | write | Start an agent (`lead_pipeline`, `lead_qualification`, `follow_up` …) and return a task id to poll with `get_task` |

**Resources**: every knowledge-base document is readable as `cortexa://knowledge/{document_id}`.

### Safety rules

- **One workspace per key.** A key can never read or change another workspace's data.
- **Read-only means read-only.** Write tools are hidden from read-only keys and refused if called by name.
- **No direct sending.** MCP clients, like agents, can only *draft* messages; a person approves them in the Outbox.
- **No system agents.** `message_delivery` and `crm_sync` can't be started from outside.
- **Everything is recorded.** Each call is logged with the key that made it (arguments, result, duration). The MCP page shows each key's last use and call count, and key creation and revocation appear in the Audit Log.
- **Revocation is immediate.** The key is checked on every request, so a revoked key stops working at the client's next call.
- **Agent tasks** started over MCP run on behalf of the admin who created the key.

### Troubleshooting

| Symptom | Cause |
| :--- | :--- |
| `401 MCP_UNAUTHORIZED` | The header is missing, the key is mistyped, or the key was revoked |
| A tool is missing from the client | The key is read-only; create a read-write key |
| `Tool '…' requires a read-write key` | Same: the tool changes data |
| The setup snippet shows the wrong host | Set `PUBLIC_API_URL` to the API's public URL |

In production, serve the API (including `/mcp`) over HTTPS. Full design notes are in [docs/CORTEXA.md](docs/CORTEXA.md#12-mcp-server).

---

## Web app

A glassmorphism interface with liquid effects (aurora blobs, frosted panels, pointer-tracking sheen, wave-filled gauges), built in pure CSS/SVG. Motion respects `prefers-reduced-motion`.

| Page | What it shows |
| :--- | :--- |
| **Overview** | System health, team, activity, and revenue and agent tiles |
| **Leads** / lead detail | Search and filters; score gauge, BANT evidence, conversation memory, live agent activity, drafts, timeline, and exactly what agents see about the lead |
| **Deals** | Kanban pipeline by stage |
| **Revenue** | Forecast, win rate, sales cycle, funnel, channel activity, agent performance, AI insights |
| **Agents** | Agent catalog with tool allowlists; live task log with history, child tasks and tool calls; cancel and retry |
| **Outbox** | Approval queue for agent drafts: edit, approve & send, discard |
| **Knowledge** | Documents and grounded Q&A with citations |
| **Integrations** | Inbound webhooks, SMTP, Slack, CRM sync, outbound webhooks, sandbox |
| **MCP** | Access keys for AI clients, with copy-paste setup for Claude Code and Claude Desktop |
| **Workspaces · Members · Audit Log · System** | Tenants, RBAC roles, audit trail, infrastructure probes |

Viewers have read-only access; Members can work leads and approve messages; Admins and Owners also manage integrations, members and MCP keys.

---

## API

All tenant endpoints live under `/api/v1/organizations/{organization_id}` and need a Bearer token from `POST /api/v1/auth/login`. The full reference is at [/docs](http://localhost:8000/docs).

| Area | Endpoints |
| :--- | :--- |
| Auth & tenancy | `/auth/register`, `/auth/login`, `/auth/me`, `/organizations`, `…/members`, `…/audit-logs` |
| Agent runtime | `…/agents`, `…/tools`, `…/tasks` (create, list, stats, detail, cancel, retry) |
| CRM | `…/leads` (CRUD, `/interactions`, `/pipeline`, `/context`), `…/deals` |
| Knowledge | `…/knowledge/documents`, `…/knowledge/search`, `…/knowledge/ask`, `…/knowledge/stats` |
| Integrations | `…/integrations` (CRUD, `/rotate-secret`), `…/outbox` (edit, `/approve`, `/discard`) |
| Revenue | `…/revenue/summary`, `…/revenue/insights` |
| MCP access | `…/mcp/keys` (list, create, `/revoke`), `…/mcp/info` |
| Inbound (public, signed) | `POST /api/v1/inbound/{integration_id}` |
| MCP (access key) | `POST /mcp` (Streamable HTTP) |

**Sending an inbound message.** Requests are signed with HMAC-SHA256 over `"<timestamp>.<body>"` using the integration's signing secret. Timestamps older than five minutes are rejected, and `external_id` makes retries idempotent.

```bash
BODY='{"email":"jane@acme.com","name":"Jane Doe","body":"Can we get pricing for 20 seats?","external_id":"form-001"}'
TS=$(date +%s)
SIG=$(printf "%s.%s" "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SIGNING_SECRET" | sed 's/^.* //')
curl -X POST "http://localhost:8000/api/v1/inbound/$INTEGRATION_ID" \
  -H "Content-Type: application/json" \
  -H "X-Cortexa-Timestamp: $TS" \
  -H "X-Cortexa-Signature: sha256=$SIG" \
  -d "$BODY"
```

Outbound webhooks (CRM sync, webhook-channel messages) use the same scheme, so receivers can verify them.

---

## Configuration

Copy `.env.example` to `.env`. The most relevant settings:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `LLM_PROVIDER` | `auto` | `anthropic`, `groq`, `heuristic`, or `auto` |
| `ANTHROPIC_API_KEY` | — | Claude credentials (or use `ant auth login`) |
| `LLM_MODEL` | `claude-opus-5-5` | Claude model |
| `GROQ_API_KEY` | — | Groq credentials |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model |
| `LLM_EFFORT` | `medium` | Reasoning effort |
| `TASK_EXECUTION_MODE` | `inline` (`worker` in Docker) | `worker`: dedicated worker; `inline`: run in the API process; `manual`: tests |
| `TASK_DEFAULT_MAX_ATTEMPTS` | `3` | Retries per agent step |
| `TASK_TIMEOUT_SECONDS` | `120` | Per-run timeout |
| `PUBLIC_API_URL` | `http://localhost:8000` | Base URL shown for inbound webhooks and the MCP endpoint |
| `MCP_ENABLED` | `true` | Serve the MCP endpoint at `/mcp` |
| `JWT_SECRET_KEY` | dev value | **Change in production** |
| `DATABASE_URL`, `REDIS_URL` | local services | Connection strings |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | API URL used by the browser (inlined at web build time) |

The full list, with descriptions, is in `apps/api/app/core/config.py`.

---

## Local development without Docker

```bash
# Databases only
docker compose up -d postgres redis

# Backend: runs agent tasks inline, so no separate worker is needed
pip install -r apps/api/requirements.txt
cd apps/api && alembic upgrade head && uvicorn app.main:app --reload
# Optional: TASK_EXECUTION_MODE=worker, and in another terminal: python -m app.worker

# Frontend
cd apps/web && npm install && npm run dev
```

`make help` lists shortcuts for setup, tests, linting, formatting, type checks, Docker and migrations.

---

## Testing & code quality

```bash
pytest                    # 127 backend tests; agents run offline, no API key needed
ruff check . && ruff format --check .
mypy apps/api/app         # strict
cd apps/web && npm run lint && npm run format:check && npm run type-check && npm run build
```

The suite covers the task state machine and runner (retries, timeouts, rollback, orchestration, cancellation, crash recovery, concurrent claiming), tools and least privilege, the Claude and Groq providers (with fake clients), RAG, webhook signatures, MCP keys and the MCP endpoint, and end-to-end API flows including RBAC and tenant isolation. CI runs all of this on every push. Tests use SQLite (the pgvector path was verified on the Docker stack, and `alembic check` confirms the migrations match the models on PostgreSQL).

---

## Repository structure

```
Cortexa/
├── apps/
│   ├── api/                      # FastAPI backend
│   │   ├── alembic/versions/     # 0001–0002 foundation · 0003 runtime · 0004 CRM · 0005 RAG · 0006 integrations · 0007 MCP
│   │   ├── app/
│   │   │   ├── agents/           # Agent contract, registry, sales agents, orchestrator, system agents
│   │   │   ├── api/              # Routes and dependencies (auth, tenant context, RBAC)
│   │   │   ├── core/             # Config, database, Redis, logging, security, errors
│   │   │   ├── domain/           # Enums, domain events, task state machine
│   │   │   ├── integrations/     # Webhook signing, channel adapters, CRM outbox
│   │   │   ├── llm/              # Claude, Groq and heuristic providers
│   │   │   ├── mcp/              # MCP server: tool catalog, handlers, /mcp endpoint
│   │   │   ├── models/           # ORM models
│   │   │   ├── rag/              # Chunking, embeddings, vector store, answers, context builder
│   │   │   ├── repositories/     # Tenant-scoped data access
│   │   │   ├── runtime/          # Task runtime, runner, dispatch
│   │   │   ├── schemas/          # Request/response models
│   │   │   ├── services/         # Business logic and units of work
│   │   │   ├── tools/            # Tool registry, executor and tools
│   │   │   └── worker.py         # python -m app.worker
│   │   └── tests/                # unit, integration, runtime, agents, rag, integrations, api, mcp
│   └── web/                      # Next.js frontend
│       └── src/
│           ├── app/(app)/        # Pages: dashboard, leads, deals, revenue, agents, outbox, knowledge, …
│           ├── components/       # agents, charts, effects (glass & liquid), layout, ui
│           └── lib/              # Typed API client, session, hooks, formatting
├── docs/CORTEXA.md               # Complete project overview
├── infrastructure/docker/        # Dockerfiles for api/worker and web
├── .github/workflows/ci.yml      # CI: backend, frontend, compose validation
├── docker-compose.yml            # postgres (pgvector), redis, api, worker, web
└── .env.example                  # Configuration template
```

---

## Documentation

- [Cortexa overview](docs/CORTEXA.md): architecture, data model, agent runtime and swarm, RAG, integrations, revenue, MCP server, security, operations, development history, limitations and future plans
- [Contributing](CONTRIBUTING.md)

---

## Roadmap & known limitations

- [x] **Iteration 1**: Engineering foundation (FastAPI, Next.js, PostgreSQL, Redis, Docker, CI/CD)
- [x] **Iteration 2**: Authentication, multi-tenancy and identity
- [x] **Iteration 3**: Core data and domain layer
- [x] **Iteration 4**: Agent runtime and task state machine
- [x] **Iteration 5**: Agent swarm orchestrator and tool registry
- [x] **Iteration 6**: Context management, vector store and RAG
- [x] **Iteration 7**: Multi-channel integrations and revenue intelligence
- [x] **Iteration 8**: MCP server (Streamable HTTP, scoped access keys)
- [ ] **Next**: Cortexa as an MCP client, so agents can use outside MCP servers (calendars, enrichment, internal systems) under per-agent allowlists and approval rules

**Known limitations**
- Enrichment infers only from a lead's own fields (title, email domain, company, website); it does not look anything up on the web.
- The default embedder is lexical: it matches shared words, not meaning. A model-backed embedder can be plugged in through the `Embedder` protocol; existing documents then need re-embedding.
- The orchestration playbook is fixed in code (enrich → qualify → act); the model reasons within steps but doesn't choose the steps.
- MCP clients authenticate with access keys only (no OAuth sign-in yet), and keys have no rate limit.

---

## License

MIT — see [LICENSE](LICENSE).
