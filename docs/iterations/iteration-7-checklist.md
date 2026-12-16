# Iteration 7 — Definition of Done: Multi-Channel Integrations & Revenue Intelligence

**Git Tag:** `v0.7.0-integrations-revenue`

---

## 1. Data
- [x] Migration `0006_integrations_revenue.py`: `integrations`, `outbound_messages`, `deals`.

## 2. Integrations
- [x] Inbound webhooks: HMAC-SHA256 signatures, five-minute replay window, idempotency on `external_id`, lead upsert, conversation analysis and pipeline for new leads.
- [x] Human-approved outbox: agents draft, members approve, `message_delivery` sends via SMTP, Slack, outbound webhook or sandbox with retries.
- [x] CRM sync through a transactional outbox: signed events for lead status and deal changes.
- [x] Signing secrets shown once; secret configuration masked; secret rotation.

## 3. Revenue Intelligence
- [x] Deals with stages, probabilities, close dates; `won` converts the lead.
- [x] Summary: pipeline by stage, weighted forecast, win rate, deal size, sales cycle, closing soon, stale deals, lead funnel, channel activity, agent performance, approval backlog.
- [x] `revenue_insights` agent: highlights, risks and recommendations.

## 4. Web
- [x] Leads, lead detail, deals, revenue, agents, outbox, knowledge and integrations pages; revenue and agent tiles on the overview.

## 5. Tests
- [x] Signature scheme (`tests/integrations/test_signing.py`).
- [x] Signed inbound webhooks, CRM sync with verifiable signatures, revenue math, RBAC and tenant isolation (`tests/api/test_swarm_api.py`).

## 6. Quality
- [x] Backend: `pytest` (102), `ruff`, `ruff format`, `mypy` strict. Frontend: ESLint, Prettier, `tsc`, production build.
- [x] Verified on the Docker stack: worker execution, pgvector search, signed inbound, approval and delivery.
