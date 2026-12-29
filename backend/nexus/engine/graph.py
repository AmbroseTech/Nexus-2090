from collections.abc import Iterable, Sequence
from graphlib import CycleError, TopologicalSorter
from typing import Protocol

from nexus.models import TaskStatus as S


class Node(Protocol):
    key: str
    depends_on: list


def check_graph(tasks: Sequence[Node]) -> None:
    """Raises ValueError with a message a model or a person can act on."""
    keys = [t.key for t in tasks]
    dup = {k for k in keys if keys.count(k) > 1}
    if dup:
        raise ValueError(f"duplicate task keys: {sorted(dup)}")
    for t in tasks:
        unknown = set(t.depends_on) - set(keys)
        if unknown:
            raise ValueError(f"{t.key} depends on unknown tasks {sorted(unknown)}")
        if t.key in t.depends_on:
            raise ValueError(f"{t.key} depends on itself")
    try:
        TopologicalSorter({t.key: t.depends_on for t in tasks}).prepare()
    except CycleError as e:
        raise ValueError(f"dependency cycle: {' -> '.join(e.args[1])}") from e


def ancestors(tasks: Iterable[Node], key: str) -> set[str]:
    deps = {t.key: t.depends_on for t in tasks}
    seen: set[str] = set()
    todo = list(deps.get(key, []))
    while todo:
        k = todo.pop()
        if k not in seen:
            seen.add(k)
            todo += deps.get(k, [])
    return seen


def dependency_state(task, by_key: dict) -> str:
    """'ready', 'wait' or 'blocked' for a task that has not started."""
    result = "ready"
    for k in task.depends_on:
        d = by_key.get(k)
        if d is None or d.gap_accepted or d.status == S.COMPLETED:
            continue
        if d.status in (S.CANCELLED, S.BLOCKED) or (d.status == S.FAILED and d.dead_letter):
            return "blocked"
        result = "wait"
    return result
