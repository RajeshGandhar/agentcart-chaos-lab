"""Seeded search over fault schedules, on all processor cores."""

from __future__ import annotations

import os
import random
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

from .faults import Schedule, random_schedule, small_schedules
from .rules import check_world
from .shop import HOSTILE_TRICKS
from .shrink import shrink
from .sim import run

CHUNK = 250
WORKERS = max(1, min(10, (os.cpu_count() or 2) - 2))  # leave the machine usable


def schedule_for(seed: int, index: int) -> Schedule:
    """Schedule number `index` of a seed. Each one can be rebuilt without the others."""
    return random_schedule(random.Random(f"{seed}/{index}"), tuple(HOSTILE_TRICKS))


def broken_rules(schedule: Schedule, bugs: Iterable[str] = (), **options) -> set[str]:
    return {v.rule for v in check_world(run(schedule, frozenset(bugs), **options))}


@dataclass
class Tally:
    schedules: int = 0
    aimed: int = 0  # schedules with at least one fault that waits for a message
    all_met: int = 0  # of those: every such fault met its message
    some_met: int = 0  # of those: at least one did
    violations: Counter = field(default_factory=Counter)
    outcomes: Counter = field(default_factory=Counter)
    kinds: Counter = field(default_factory=Counter)
    digests: set = field(default_factory=set)
    failures: list = field(default_factory=list)

    def add(self, other: Tally) -> None:
        self.schedules += other.schedules
        self.aimed += other.aimed
        self.all_met += other.all_met
        self.some_met += other.some_met
        for name in ("violations", "outcomes", "kinds"):
            getattr(self, name).update(getattr(other, name))
        self.digests |= other.digests
        self.failures += other.failures


def _explore_chunk(job: tuple) -> Tally:
    seed, start, stop, bugs, small = job
    tally = Tally()
    schedules = small_schedules()[start:stop] if small else [schedule_for(seed, i) for i in range(start, stop)]
    for offset, schedule in enumerate(schedules):
        world = run(schedule, bugs)
        found = {v.rule for v in check_world(world)}
        tally.schedules += 1
        tally.digests.add(schedule.digest())
        aimed = {i for i, e in enumerate(schedule.events) if e.aimed}
        tally.aimed += bool(aimed)
        tally.all_met += bool(aimed) and aimed <= world.fired
        tally.some_met += bool(aimed & world.fired)
        tally.kinds.update(schedule.events[i].kind for i in world.fired)
        tally.outcomes.update(p.status for p in world.agent.purchases.values())
        tally.violations.update(found)
        if found:
            tally.failures.append((start + offset, sorted(found), schedule.to_json()))
    return tally


def explore(seed: int, count: int, bugs: frozenset[str] = frozenset()) -> Tally:
    """Run `count` schedules from the seed. A large search also spends part of them on every small
    schedule there is. A short one does not: they hold message faults only and would crowd out the rest."""
    n_small = len(small_schedules())
    n_small = n_small if count >= 5 * n_small else 0
    jobs = [(seed, i, min(i + CHUNK, n_small), bugs, True) for i in range(0, n_small, CHUNK)]
    jobs += [(seed, i, min(i + CHUNK, count - n_small), bugs, False) for i in range(0, count - n_small, CHUNK)]
    total = Tally()
    with ProcessPoolExecutor(WORKERS) as pool:
        for tally in pool.map(_explore_chunk, jobs):
            total.add(tally)
    return total


def find_and_shrink(job: tuple[int, str, int]) -> dict | None:
    """Search one seed's random schedules for a failure of one planted bug, then shrink it.

    A schedule counts only if the reference system survives it, so the bug is what broke it.
    """
    seed, bug, limit = job
    for index in range(limit):
        schedule = schedule_for(seed, index)
        rules = broken_rules(schedule, {bug})
        if not rules or broken_rules(schedule):
            continue
        rule = sorted(rules)[0]
        small, runs = shrink(schedule, lambda s, r=rule: r in broken_rules(s, {bug}) and not broken_rules(s))
        return {
            "bug": bug,
            "rule": rule,
            "seed": seed,
            "schedules_tried": index + 1,
            "events_before": len(schedule),
            "events_after": len(small),
            "shrink_runs": runs,
            "schedule": small.to_json(),
        }
    return None
