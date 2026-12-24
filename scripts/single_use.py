"""How many planted bugs stop hurting the buyer if the provider accepts each payment mandate once?

AP2 v0.2 does not ask for this. Writes results/single_use.json.
"""

from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor

from common import save

from agentcart.bugs import BUGS
from agentcart.explore import WORKERS, broken_rules, schedule_for

SEED, SCHEDULES = 11, 1_500


def count(job: tuple[str, bool]) -> int:
    bug, single_use = job
    options = {"psp_options": {"one_mandate_one_charge": single_use}}
    return sum(bool(broken_rules(schedule_for(SEED, i), {bug} if bug else (), **options)) for i in range(SCHEDULES))


def main() -> int:
    names = ("", *BUGS)
    with ProcessPoolExecutor(WORKERS) as pool:
        numbers = list(pool.map(count, [(b, s) for b in names for s in (False, True)]))
    rows = [{"bug": b or "none", "failures": numbers[2 * i], "failures_single_use": numbers[2 * i + 1]} for i, b in enumerate(names)]
    harmless = [r["bug"] for r in rows if r["failures"] and not r["failures_single_use"]]
    save("single_use.json", {"seed": SEED, "schedules_per_bug": SCHEDULES, "made_harmless": harmless, "rows": rows})
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    sys.exit(main())
