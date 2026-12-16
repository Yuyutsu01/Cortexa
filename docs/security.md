# Cortexa — Security & Multi-Tenancy Architecture

This document outlines the security controls, tenant isolation mechanisms, authentication workflows, and Role-Based Access Control (RBAC) policies implemented across Cortexa.

---

## 1. Multi-Tenant Isolation Strategy (Defense in Depth)

Cortexa enforces tenant isolation across three distinct architectural boundaries:

```mermaid
graph TD
    A[Incoming Request] --> B[API Layer: TenantContext Dependency]
    B -->|Resolves membership & RBAC role| C[Service Layer: Explicit Tenant Validation]
    C -->|Mandatory organization_id| D[Data Layer: TenantRepository]
    D -->|PostgreSQL Indexed Foreign Keys & Cascades| E[(Database Isolation)]
```

1. **Boundary 1: API Route Guards (`TenantContext`)**:
   - Every tenant endpoint requires the `get_tenant_context` dependency.
   - It decodes the JWT, verifies the caller's active membership in the target organization, and attaches the caller's verified `UserRole`. Non-members receive an immediate `403 Forbidden`.
2. **Boundary 2: Service Layer Parameterization**:
   - Services accept explicit `organization_id` parameters and check cross-tenant boundaries before mutating records.
3. **Boundary 3: Data Layer Enforced Scoping (`TenantRepository`)**:
   - Queries constructed by `TenantRepository` unconditionally inject `WHERE organization_id = :org_id`.
   - Mutation and deletion methods verify `instance.organization_id == organization_id` before executing updates.

---

## 2. Role-Based Access Control (RBAC) Matrix

| Permission / Action | OWNER | ADMIN | MEMBER | VIEWER |
| :--- | :---: | :---: | :---: | :---: |
| **View Organization Workspace** | ✅ | ✅ | ✅ | ✅ |
| **View Organization Members** | ✅ | ✅ | ✅ | ✅ |
| **Update Organization Settings** | ✅ | ✅ | ❌ | ❌ |
| **Invite / Add Members** | ✅ | ✅ | ❌ | ❌ |
| **Change Member Roles** | ✅ | ✅ | ❌ | ❌ |
| **Remove Members** | ✅ | ✅ | ❌ | ❌ |
| **View Audit Trail Logs** | ✅ | ✅ | ❌ | ❌ |
| **Delete / Archive Organization** | ✅ | ❌ | ❌ | ❌ |
| **View leads, deals, tasks, knowledge, outbox, revenue** | ✅ | ✅ | ✅ | ✅ |
| **Create / edit leads, deals, interactions, knowledge** | ✅ | ✅ | ✅ | ❌ |
| **Run agents, cancel / retry tasks** | ✅ | ✅ | ✅ | ❌ |
| **Approve, edit or discard outbound messages** | ✅ | ✅ | ✅ | ❌ |
| **Manage integrations & rotate signing secrets** | ✅ | ✅ | ❌ | ❌ |

---

## 3. Authentication & Password Hygiene

- **Password Storage**: Passwords are never stored in plaintext. They are salted and hashed using `bcrypt` directly.
- **JWT Tokens**: Session access tokens are signed using `HS256` with expiration lifetimes configured via `ACCESS_TOKEN_EXPIRE_MINUTES`.
- **Token Claims**: Access tokens carry the user UUID in the `sub` claim and validate timestamp bounds (`exp`, `iat`).

---

## 4. Audit Trail & Traceability

- Every administrative action, member addition, role change, and profile modification produces a structured `AuditLog` entry.
- Request correlation middleware tags every request with an `X-Request-ID` and client IP address, enabling end-to-end audit reconstruction.
- Audit records are immutable once persisted.
- Agent activity is audited at two levels: business actions (`agent_task.*`, `lead.*`, `deal.*`, `knowledge.*`, `integration.*`, `message.*`) in the audit trail, and every individual tool call in `tool_invocations`.

---

## 5. Webhook Security

- **Inbound** webhooks authenticate with an HMAC-SHA256 signature over `"<timestamp>.<raw body>"` using a per-integration secret, compared in constant time. Requests outside a five-minute window are rejected (replay protection), and an `external_id` makes delivery idempotent.
- Unknown, disabled and wrongly-typed integrations return the same `401` as a bad signature, so the endpoint does not reveal which integrations exist.
- **Outbound** webhooks (CRM sync, outbound messages) are signed with the same scheme, so receivers can verify they came from Cortexa.
- Signing secrets are returned only on creation and rotation. Secret configuration values (SMTP passwords, webhook URLs) are masked in every API response.

## 6. AI Agent Safety

- **Human approval gate**: agents can only create `draft` messages. Delivery happens only after a member approves a message, and approval is audited.
- **Least privilege**: each agent declares the tools it may call; the executor rejects anything else. Tools validate their arguments and are tenant-scoped through `TenantRepository`.
- **Validated model output**: Claude is called with structured outputs; results are parsed into Pydantic models (and clamped where numeric) before anything is written. A refusal falls back to deterministic logic instead of writing unvalidated output.
- **No silent failures**: agent writes and their task transition commit atomically; failures roll back the agent's changes and are recorded with the error.
- **Data sent to the model**: when a model provider is enabled, lead profile fields, interaction text and retrieved knowledge passages for the lead being processed are sent to that provider (the Anthropic API or Groq). Leave `LLM_PROVIDER=heuristic` (or provide no credentials) to keep all processing local.
