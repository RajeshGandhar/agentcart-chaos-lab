"""Does the official conformance suite notice the planted shop bugs? Writes results/suite_vs_lab.json.

The suite tests shops, so only the seven shop bugs are in scope. It checks messages and does not
claim to check money under faults: this measures the gap between the two, not a fault of the suite.
"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

from common import save
from conformance import measure

from agentcart.bugs import BUGS, owner
from agentcart.explore import find_and_shrink


def compare(bug: str) -> dict:
    with_bug = measure(bug)
    return {"bug": bug, "failed_tests": sorted(with_bug["failures"]), "passes": with_bug["passes"]}


def main() -> int:
    bugs = [b for b in BUGS if owner(b) == "shop"]
    clean = measure()
    with ThreadPoolExecutor(2) as pool:  # each run starts 15 processes
        rows = list(pool.map(compare, bugs))
    for row in rows:
        row["tests_lost"] = sorted(set(clean["passes"]) - set(row.pop("passes")))
        row["suite_notices"] = bool(row["failed_tests"] or row["tests_lost"])
        found = find_and_shrink((7, row["bug"], 1_500))
        row["lab_finds"] = found is not None
        row["lab_rule"] = found and found["rule"]
        row["lab_events"] = found and found["events_after"]
    result = {
        "clean_run": {k: clean[k] for k in ("suite_commit", "tests", "passed", "failed")},
        "shop_bugs": len(rows),
        "suite_notices": sum(r["suite_notices"] for r in rows),
        "lab_finds": sum(r["lab_finds"] for r in rows),
        "rows": rows,
    }
    save("suite_vs_lab.json", result)
    print({k: result[k] for k in ("shop_bugs", "suite_notices", "lab_finds")})
    for r in rows:
        print(r["bug"], r["failed_tests"], r["tests_lost"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
