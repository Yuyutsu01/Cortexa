"""Domain Enums Module.

Defines strongly-typed enumerations for RBAC roles, audit actions, and entity statuses.
"""

from enum import StrEnum


class UserRole(StrEnum):
    """Role-Based Access Control (RBAC) levels within an Organization."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"

    @classmethod
    def can_manage_roles(cls, role: "UserRole") -> bool:
        """Check if role has permission to change member roles."""
        return role in (cls.OWNER, cls.ADMIN)

    @classmethod
    def can_manage_organization(cls, role: "UserRole") -> bool:
        """Check if role has permission to update organization settings."""
        return role in (cls.OWNER, cls.ADMIN)

    @classmethod
    def can_delete_organization(cls, role: "UserRole") -> bool:
        """Check if role has permission to delete the organization."""
        return role == cls.OWNER


class OrgStatus(StrEnum):
    """Lifecycle status of an Organization."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class AuditAction(StrEnum):
    """Audited domain actions recorded in the system."""

    # User lifecycle actions
    USER_REGISTERED = "user.registered"
    USER_LOGIN = "user.login"
    USER_LOGOUT = "user.logout"
    USER_UPDATED = "user.updated"
    USER_DEACTIVATED = "user.deactivated"

    # Organization actions
    ORG_CREATED = "organization.created"
    ORG_UPDATED = "organization.updated"
    ORG_ARCHIVED = "organization.archived"

    # Membership & RBAC actions
    MEMBER_ADDED = "membership.added"
    MEMBER_ROLE_CHANGED = "membership.role_changed"
    MEMBER_REMOVED = "membership.removed"

    # Agent runtime actions
    TASK_CREATED = "agent_task.created"
    TASK_CANCELLED = "agent_task.cancelled"
    TASK_RETRIED = "agent_task.retried"

    # CRM actions
    LEAD_CREATED = "lead.created"
    LEAD_UPDATED = "lead.updated"
    LEAD_DELETED = "lead.deleted"
    DEAL_CREATED = "deal.created"
    DEAL_UPDATED = "deal.updated"
    DEAL_DELETED = "deal.deleted"

    # Knowledge actions
    KNOWLEDGE_ADDED = "knowledge.added"
    KNOWLEDGE_DELETED = "knowledge.deleted"

    # Integration & messaging actions
    INTEGRATION_CREATED = "integration.created"
    INTEGRATION_UPDATED = "integration.updated"
    INTEGRATION_DELETED = "integration.deleted"
    INTEGRATION_SECRET_ROTATED = "integration.secret_rotated"
    MESSAGE_APPROVED = "message.approved"
    MESSAGE_DISCARDED = "message.discarded"

    # MCP access
    MCP_KEY_CREATED = "mcp_key.created"
    MCP_KEY_REVOKED = "mcp_key.revoked"


class TaskStatus(StrEnum):
    """Lifecycle states of an agent task (see app.domain.task_state)."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class LeadStatus(StrEnum):
    """Sales funnel position of a lead."""

    NEW = "new"
    ENRICHED = "enriched"
    QUALIFIED = "qualified"
    UNQUALIFIED = "unqualified"
    CONTACTED = "contacted"
    MEETING_SCHEDULED = "meeting_scheduled"
    CONVERTED = "converted"
    LOST = "lost"


class Channel(StrEnum):
    """Communication channel of an interaction or message."""

    EMAIL = "email"
    CALL = "call"
    MEETING = "meeting"
    CHAT = "chat"
    SLACK = "slack"
    SMS = "sms"
    WEBHOOK = "webhook"
    NOTE = "note"


class Direction(StrEnum):
    """Direction of an interaction relative to the organization."""

    INBOUND = "inbound"
    OUTBOUND = "outbound"
    INTERNAL = "internal"


class DealStage(StrEnum):
    """Pipeline stage of a deal."""

    PROSPECTING = "prospecting"
    QUALIFICATION = "qualification"
    PROPOSAL = "proposal"
    NEGOTIATION = "negotiation"
    WON = "won"
    LOST = "lost"

    @property
    def is_closed(self) -> bool:
        return self in (DealStage.WON, DealStage.LOST)

    @property
    def default_probability(self) -> int:
        return {
            DealStage.PROSPECTING: 10,
            DealStage.QUALIFICATION: 25,
            DealStage.PROPOSAL: 50,
            DealStage.NEGOTIATION: 75,
            DealStage.WON: 100,
            DealStage.LOST: 0,
        }[self]


class IntegrationType(StrEnum):
    """Kinds of channel integrations."""

    INBOUND_WEBHOOK = "inbound_webhook"
    SLACK = "slack"
    EMAIL_SMTP = "email_smtp"
    OUTBOUND_WEBHOOK = "outbound_webhook"
    CRM_WEBHOOK = "crm_webhook"
    SANDBOX = "sandbox"


class IntegrationStatus(StrEnum):
    """Whether an integration is in use."""

    ACTIVE = "active"
    DISABLED = "disabled"


class MessageStatus(StrEnum):
    """Approval and delivery state of an outbound message."""

    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"
    FAILED = "failed"
    DISCARDED = "discarded"


class McpScope(StrEnum):
    """What an MCP access key may do: read data only, or also change it."""

    READ = "read"
    WRITE = "write"
