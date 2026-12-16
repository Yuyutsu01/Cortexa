# Iteration 5 — Definition of Done: Agent Swarm Orchestrator & Tool Registry

**Git Tag:** `v0.5.0-agent-swarm`

---

## 1. Data
- [x] Migration `0004_crm_swarm_and_tools.py`: `leads`, `interactions`, `tool_invocations`.
- [x] Lead CRUD with tenant-scoped email de-duplication, search, status filter and sorting; interaction timeline.

## 2. Tool Registry
- [x] Typed tools with Pydantic arguments exported as Claude tool definitions.
- [x] `ToolExecutor`: argument validation, per-agent allowlist, tenant scoping, `tool_invocations` audit (arguments, result, error, duration).
- [x] Tools: `get_lead`, `update_lead`, `list_interactions`, `log_interaction`, `upsert_deal_for_lead`, `find_meeting_slots`, `search_knowledge`, `get_lead_context`, `draft_message`, `revenue_snapshot`.

## 3. Agents
- [x] Lead enrichment, lead qualification (BANT with evidence), conversation analysis, follow-up writer, meeting scheduler.
- [x] `lead_pipeline` orchestrator: enrich → qualify → deal + follow-up (+ meeting) or nurture.
- [x] Claude via the Anthropic SDK with structured outputs, explicit effort and server-side refusal fallbacks; deterministic heuristics when no model is configured; engine recorded on every output.
- [x] Groq provider (`openai/gpt-oss-120b` default) with JSON Schema output, JSON-mode fallback, validation with one corrective retry, and error mapping (`tests/agents/test_groq_provider.py`).

## 4. Tests
- [x] Provider request shape, refusal and truncation handling (`tests/agents/test_llm_provider.py`).
- [x] Heuristic enrichment, scoring and conversation analysis (`tests/agents/test_heuristics.py`).
- [x] Executor validation, least privilege, audit trail, tenant scoping, meeting slots (`tests/agents/test_tools.py`).
- [x] End-to-end pipeline through the API (`tests/api/test_swarm_api.py`).

## 5. Quality
- [x] All backend checks pass; verified end-to-end on the Docker stack.
