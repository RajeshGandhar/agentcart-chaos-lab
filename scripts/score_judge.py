"""Score the judge on generated disputes and save the result with the judge's own hash.

    python scripts/score_judge.py LABEL {planted|unseen1|unseen2|review|controls} SEED COUNT
"""

import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agentcart import disputes
from agentcart.explore import WORKERS

SETS = {"planted": "CASES", "unseen1": "UNSEEN_CASES", "unseen2": "UNSEEN2_CASES", "review": "REVIEW_CASES", "controls": "CONTROLS"}


def score(which: str, seed: int, count: int) -> dict:
    cases = getattr(disputes, SETS[which])
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(disputes.make_dispute, [(seed, i, cases) for i in range(count)], chunksize=4))
    by_case = Counter((r["case"], r["agrees"]) for r in rows)
    by_mode = Counter((r["evidence"], r["agrees"]) for r in rows)
    return {
        "judge_sha256": hashlib.sha256((ROOT / "agentcart/verdict.py").read_bytes()).hexdigest()[:16],
        "set": which,
        "seed": seed,
        "disputes": count,
        "agree": sum(r["agrees"] for r in rows),
        "agreement_pct": round(100 * sum(r["agrees"] for r in rows) / count, 2),
        "by_case": {c: [by_case[c, True], by_case[c, True] + by_case[c, False]] for c in cases},
        "by_evidence": {m: [by_mode[m, True], by_mode[m, True] + by_mode[m, False]] for m in disputes.MODES},
        "misses": [r for r in rows if not r["agrees"]],
    }


if __name__ == "__main__":
    label, which, seed, count = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    result = {"label": label, **score(which, seed, count)}
    result["misses"] = [{k: m[k] for k in ("index", "case", "evidence", "truth", "verdict", "reasons")} for m in result["misses"]]
    path = ROOT / "results" / "judge" / f"{label}.json"
    path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(label, result["agree"], "/", count, result["by_case"], result["by_evidence"])
