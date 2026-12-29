from nexus.errors import InvalidTransition
from nexus.models import Task, now
from nexus.models import TaskStatus as S

TRANSITIONS: dict[S, set[S]] = {
    S.PENDING: {S.READY, S.BLOCKED, S.CANCELLED},
    S.READY: {S.RUNNING, S.PENDING, S.BLOCKED, S.FAILED, S.CANCELLED},
    S.RUNNING: {S.VERIFYING, S.WAITING, S.FAILED, S.READY, S.CANCELLED},
    S.WAITING: {S.READY, S.FAILED, S.CANCELLED},
    S.VERIFYING: {S.COMPLETED, S.FAILED, S.READY, S.CANCELLED},
    S.FAILED: {S.RETRYING, S.READY, S.CANCELLED},
    S.RETRYING: {S.READY, S.CANCELLED},
    S.BLOCKED: {S.PENDING, S.READY, S.CANCELLED},
    S.COMPLETED: set(),
    S.CANCELLED: set(),
}
TERMINAL = {S.COMPLETED, S.CANCELLED}


def transition(task: Task, to: S) -> S:
    """The only way a task changes state. Returns the previous state."""
    cur = S(task.status)
    if to not in TRANSITIONS[cur]:
        raise InvalidTransition(f"{task.key}: {cur} -> {to} is not allowed")
    task.status = to
    if to == S.RUNNING and task.started_at is None:
        task.started_at = now()
    if to in TERMINAL or to == S.FAILED:
        task.finished_at = now()
    if to in (S.READY, S.RUNNING):
        task.finished_at = None
    return cur
