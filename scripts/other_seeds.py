"""Do the results hang on the seeds this project happened to use?

A reviewer's question. Looks for every planted bug again with five seeds that are used nowhere else in this
repository, and explores the reference system with three of them. Writes results/other_seeds.json.
"""

from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor

from common import save

from agentcart.bugs import BUGS
from agentcart.explore import WORKERS, explore, find_and_shrink

SEEDS = (5150, 2027, 31337, 424242, 9_000_001)
SCHEDULES = 1_500  # the search limit for each bug and seed, as in verify.py
EXPLORED = 1_000  # schedules for each of the first three seeds, with no bug planted


def main() -> int:
    jobs = [(seed, bug, SCHEDULES) for bug in BUGS for seed in SEEDS]
    with ProcessPoolExecutor(WORKERS) as pool:
        results = list(pool.map(find_and_shrink, jobs))
    rows = [
        {"bug": bug, "seed": seed, "found": hit is not None} | {key: hit and hit[key] for key in ("schedules_tried", "events_after")}
        for (seed, bug, _), hit in zip(jobs, results, strict=True)
    ]
    clean = [{"seed": seed, "schedules": EXPLORED, "reference_failures": len(explore(seed, EXPLORED).failures)} for seed in SEEDS[:3]]
    found = [r for r in rows if r["found"]]
    data = {
        "seeds": list(SEEDS), "bugs": len(BUGS), "searches": len(rows), "found": len(found), "schedules_per_search": SCHEDULES,
        "most_events": max((r["events_after"] for r in found), default=0),
        "missed": [[r["bug"], r["seed"]] for r in rows if not r["found"]],
        "reference_schedules": sum(c["schedules"] for c in clean), "reference_failures": sum(c["reference_failures"] for c in clean),
        "reference": clean, "rows": rows,
    }  # fmt: skip
    save("other_seeds.json", data)
    print(f"{data['found']} of {data['searches']} searches found their bug, longest shrunk story {data['most_events']} events")
    print(f"{data['reference_failures']} of {data['reference_schedules']} schedules broke a rule in the reference system")
    return 0


if __name__ == "__main__":
    sys.exit(main())
