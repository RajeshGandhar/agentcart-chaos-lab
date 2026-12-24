"""Generate disputes with a known truth, then see whether the judge finds it."""

from __future__ import annotations

import random

from .bugs import BUGS, REVIEW, UNSEEN, UNSEEN2, owner
from .evidence import collect, damage
from .explore import broken_rules, schedule_for
from .faults import Schedule
from .rules import check_world
from .sim import run
from .verdict import judge

MODES = ("complete", "withheld", "forged", "gaps")
CASES = tuple(BUGS)
CONTROLS = ("nobody",)  # runs in which nothing went wrong: the judge must accuse no one
UNSEEN_CASES = tuple(UNSEEN)
UNSEEN2_CASES = tuple(UNSEEN2)
REVIEW_CASES = tuple(REVIEW)


def _without_hostility(schedule: Schedule) -> Schedule:
    return Schedule(schedule.buys, tuple(e for e in schedule.events if e.kind != "hostile"), schedule.currency)


def truth_of(schedule: Schedule, bug: str) -> set[str]:
    """Whoever misbehaved and mattered: with that party repaired, nothing goes wrong.

    This is decided by running the counterfactual, not by the judge's reasoning.
    """
    guilty = {owner(bug)} if not broken_rules(schedule) else set()
    calm = _without_hostility(schedule)
    if calm != schedule and not broken_rules(calm, {bug}):
        guilty.add("shop")
    return guilty


def make_dispute(job: tuple[int, int, tuple[str, ...]]) -> dict:
    """Dispute number `index` of a seed, judged. Returns truth, verdict and how to replay it."""
    seed, index, cases = job
    case = cases[index % len(cases)]
    mode = MODES[(index // len(cases)) % len(MODES)]
    for attempt in range(5_000):
        schedule = schedule_for(seed, index * 5_000 + attempt)
        bugs = frozenset() if case == "nobody" else frozenset({case})
        world = run(schedule, bugs)
        broken = {v.rule for v in check_world(world)}
        if bool(broken) != (case == "nobody"):
            break
    else:
        raise RuntimeError(f"no dispute found for {case}")
    truth = set() if case == "nobody" else truth_of(schedule, case)
    rng = random.Random(f"damage/{seed}/{index}")
    culprit = sorted(truth)[0] if truth else rng.choice(("shop", "psp", "agent"))
    verdict = judge(damage(collect(world), mode, culprit, rng))
    return {
        "index": index,
        "case": case,
        "evidence": mode,
        "broken_rules": sorted(broken),
        "truth": sorted(truth),
        "verdict": sorted(verdict.parties),
        "agrees": verdict.parties == truth,
        "reasons": [f"{b.party}: {b.reason}" for b in verdict.breaches],
        "schedule": schedule.to_json(),
    }
