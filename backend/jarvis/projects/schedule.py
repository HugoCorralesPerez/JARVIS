"""Planificación determinista: orden, fechas, holguras y camino crítico. Aquí no interviene ningún modelo."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

HOURS_PER_DAY = 6


@dataclass(frozen=True)
class Slot:
    start: date
    finish: date
    slack: int  # días laborables que puede retrasarse sin mover el final
    critical: bool


def topological(nodes: Iterable[str], depends: Mapping[str, Iterable[str]]) -> list[str]:
    """Orden válido de ejecución. Lanza ValueError si hay un ciclo."""
    order: list[str] = []
    state: dict[str, int] = {}
    known = list(nodes)
    present = set(known)

    def visit(node: str, trail: tuple[str, ...]) -> None:
        if state.get(node) == 2:
            return
        if state.get(node) == 1:
            raise ValueError(f"Dependencia circular: {' → '.join((*trail[trail.index(node) :], node))}")
        state[node] = 1
        for parent in depends.get(node, ()):
            if parent in present:
                visit(parent, (*trail, node))
        state[node] = 2
        order.append(node)

    for node in known:
        visit(node, ())
    return order


def workday(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def add_workdays(day: date, count: int) -> date:
    day = workday(day)
    for _ in range(count):
        day = workday(day + timedelta(days=1))
    return day


def workdays_between(first: date, second: date) -> int:
    if second < first:
        return -workdays_between(second, first)
    days = (second - first).days
    return sum(1 for offset in range(1, days + 1) if (first + timedelta(days=offset)).weekday() < 5)


def duration(hours: float | None) -> int:
    return max(1, math.ceil((hours or HOURS_PER_DAY) / HOURS_PER_DAY))


def plan(tasks: Mapping[str, dict], depends: Mapping[str, list[str]], start: date) -> dict[str, Slot]:
    """Cada tarea: {estimate_hours, start_date?, due_date?, done?}. Las fechas puestas a mano se respetan."""
    order = topological(tasks, depends)
    early: dict[str, tuple[date, date]] = {}
    for key in order:
        task = tasks[key]
        begin = workday(start)
        for parent in depends.get(key, []):
            if parent in early:
                begin = max(begin, add_workdays(early[parent][1], 1))
        if task.get("start_date"):
            begin = max(begin, date.fromisoformat(task["start_date"]))
        finish = add_workdays(begin, duration(task.get("estimate_hours")) - 1)
        if task.get("due_date") and not task.get("estimate_hours"):
            finish = max(finish, date.fromisoformat(task["due_date"]))
        early[key] = (begin, finish)
    if not early:
        return {}
    end = max(finish for _, finish in early.values())
    slack: dict[str, int] = {}
    children: dict[str, list[str]] = {key: [] for key in order}
    for key in order:
        for parent in depends.get(key, []):
            if parent in children:
                children[parent].append(key)
    for key in reversed(order):
        finish = early[key][1]
        limits = [workdays_between(finish, early[child][0]) - 1 + slack[child] for child in children[key]]
        slack[key] = max(0, min(limits) if limits else workdays_between(finish, end))
    return {key: Slot(*early[key], slack=slack[key], critical=slack[key] == 0) for key in order}
