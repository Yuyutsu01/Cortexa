"""Agent Task State Machine.

Single source of truth for which lifecycle transitions an agent task may make.
Every status change in the runtime goes through :func:`assert_transition`, so an
illegal move (e.g. reviving a cancelled task by accident) fails loudly instead of
silently corrupting execution history.

    PENDING ──claim──▶ RUNNING ──ok──────▶ SUCCEEDED
       ▲                │  │  └─waits on──▶ WAITING ──children done──▶ PENDING
       │                │  └──error, attempts left──▶ PENDING (backoff)
       │                └──error, no attempts left──▶ FAILED
       └──────────── retry ─────────────── FAILED / CANCELLED
    PENDING / RUNNING / WAITING ──cancel──▶ CANCELLED
"""

from app.core.exceptions import DomainRuleError
from app.domain.enums import TaskStatus

TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELLED}
)
ACTIVE_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.WAITING}
)

ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELLED}),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.SUCCEEDED,
            TaskStatus.WAITING,
            TaskStatus.PENDING,  # retry with backoff, or stale-lock recovery
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.WAITING: frozenset({TaskStatus.PENDING, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.SUCCEEDED: frozenset(),
    TaskStatus.FAILED: frozenset({TaskStatus.PENDING}),  # manual retry
    TaskStatus.CANCELLED: frozenset({TaskStatus.PENDING}),  # manual retry
}


class InvalidTaskTransitionError(DomainRuleError):
    """Raised when a task is asked to move between two states the machine forbids."""

    def __init__(self, current: TaskStatus, target: TaskStatus) -> None:
        super().__init__(
            f"Task cannot move from '{current.value}' to '{target.value}'",
            code="INVALID_TASK_TRANSITION",
        )
        self.current = current
        self.target = target


def can_transition(current: TaskStatus, target: TaskStatus) -> bool:
    """Return whether ``current -> target`` is a legal lifecycle move."""
    return target in ALLOWED_TRANSITIONS[current]


def assert_transition(current: TaskStatus, target: TaskStatus) -> None:
    """Raise :class:`InvalidTaskTransitionError` unless ``current -> target`` is legal."""
    if not can_transition(current, target):
        raise InvalidTaskTransitionError(current, target)


def is_terminal(status: TaskStatus) -> bool:
    """Terminal tasks never run again unless explicitly retried."""
    return status in TERMINAL_STATUSES
