"""Shrink a failing schedule to a short story that still breaks the same rule."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace

from .faults import Schedule


def _smaller(s: Schedule) -> Iterator[Schedule]:
    """Simpler neighbours, biggest simplification first."""
    if len(s.buys) > 1:
        for buy in s.buys:
            rest = tuple(b for b in s.buys if b != buy)
            events = tuple(e for e in s.events if not e.at.startswith(f"{buy.id}:") and e.at != buy.id)
            yield replace(s, buys=rest, events=events)
    size = len(s.events) // 2
    while size >= 1:
        for start in range(0, len(s.events), size):
            yield replace(s, events=s.events[:start] + s.events[start + size :])
        size //= 2
    if s.currency != "USD":
        yield replace(s, currency="USD")
    for i, buy in enumerate(s.buys):
        for change in ({"start_ms": 0}, {"discount": ""}, {"quantity": 1}, {"quantity": 2}, {"budget_pct": 100}):
            (field, value), = change.items()
            old = getattr(buy, field)
            if old != value and not (field == "quantity" and old < value):
                yield replace(s, buys=s.buys[:i] + (replace(buy, **change),) + s.buys[i + 1 :])


def shrink(schedule: Schedule, still_fails: Callable[[Schedule], bool]) -> tuple[Schedule, int]:
    """Return the smallest schedule found and how many runs it took.

    The result is minimal in this sense: no single event can be removed from it.
    """
    runs, progress = 0, True
    while progress:
        progress = False
        for candidate in _smaller(schedule):
            runs += 1
            if still_fails(candidate):
                schedule, progress = candidate, True
                break
    return schedule, runs
