"""Unit tests for the agent task state machine."""

import pytest

from app.domain.enums import TaskStatus
from app.domain.task_state import (
    ALLOWED_TRANSITIONS,
    InvalidTaskTransitionError,
    assert_transition,
    can_transition,
    is_terminal,
)


def test_every_status_has_a_transition_rule() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(TaskStatus)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (TaskStatus.PENDING, TaskStatus.RUNNING),
        (TaskStatus.RUNNING, TaskStatus.SUCCEEDED),
        (TaskStatus.RUNNING, TaskStatus.WAITING),
        (TaskStatus.RUNNING, TaskStatus.PENDING),
        (TaskStatus.WAITING, TaskStatus.PENDING),
        (TaskStatus.FAILED, TaskStatus.PENDING),
    ],
)
def test_legal_transitions(current: TaskStatus, target: TaskStatus) -> None:
    assert can_transition(current, target)
    assert_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (TaskStatus.SUCCEEDED, TaskStatus.PENDING),
        (TaskStatus.SUCCEEDED, TaskStatus.RUNNING),
        (TaskStatus.PENDING, TaskStatus.SUCCEEDED),
        (TaskStatus.CANCELLED, TaskStatus.RUNNING),
        (TaskStatus.WAITING, TaskStatus.SUCCEEDED),
    ],
)
def test_illegal_transitions_raise(current: TaskStatus, target: TaskStatus) -> None:
    assert not can_transition(current, target)
    with pytest.raises(InvalidTaskTransitionError) as exc:
        assert_transition(current, target)
    assert exc.value.code == "INVALID_TASK_TRANSITION"
    assert exc.value.status_code == 409


def test_terminal_statuses() -> None:
    assert {s for s in TaskStatus if is_terminal(s)} == {
        TaskStatus.SUCCEEDED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    }
