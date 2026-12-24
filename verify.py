"""Run every acceptance check in SPEC.md and print each with its measured number.

    python verify.py          all checks, about five minutes, needs git and the network for check 5
    python verify.py --fast   1,000 schedules and no conformance suite, under two minutes, offline

The full run rewrites its files in results/. Exit code 0 only if every check that ran passed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]


def use_project_python() -> None:
    """Continue in .venv if this Python lacks the packages."""
    try:
        import cryptography  # noqa: F401
        import ucp_sdk  # noqa: F401
        import yaml  # noqa: F401
    except ImportError:
        local = next((p for p in (ROOT / ".venv/Scripts/python.exe", ROOT / ".venv/bin/python") if p.exists()), None)
        if local is None or Path(sys.executable) == local:
            raise SystemExit("Install the packages first: python -m pip install -r requirements.txt") from None
        raise SystemExit(subprocess.call([str(local), str(ROOT / "verify.py"), *sys.argv[1:]])) from None


if __name__ == "__main__":
    use_project_python()

import random  # noqa: E402

from agentcart import versions  # noqa: E402
from agentcart.bugs import BUGS  # noqa: E402
from agentcart.disputes import CASES, CONTROLS, MODES, make_dispute  # noqa: E402
from agentcart.evidence import collect  # noqa: E402
from agentcart.explore import WORKERS, explore, find_and_shrink  # noqa: E402
from agentcart.faults import CURRENCIES, NETWORK, SKUS, WORLD, Buy, Schedule  # noqa: E402
from agentcart.lab import Lab  # noqa: E402
from agentcart.rules import check_world  # noqa: E402
from agentcart.sim import run  # noqa: E402
from agentcart.timeline import render_html  # noqa: E402

PURCHASES, HTTP_PURCHASES = 1_000, 100
BUG_SEED, DISPUTE_SEED, EXPLORE_SEED = 7, 9_002, 1  # DISPUTE_SEED was never used while the judge was being changed
DISPUTES, CONTROLLED, REPLAYS, MAX_EVENTS, MIN_AGREEMENT = 300, 100, 20, 8, 95.0
SCHEDULES, FAST_SCHEDULES = 52_000, 1_100  # a few more than needed: random schedules can repeat and must not count twice

Result = tuple[bool, str, dict]


def fair_weather(index: int, purchases: int = 1) -> Schedule:
    """Ordinary purchases with varied goods, quantities, currencies and discount codes. No fault."""
    rng = random.Random(f"clean/{index}")
    buys = tuple(
        Buy(f"p{i + 1}", rng.choice(SKUS), rng.randint(1, 5), 100, rng.choice(("", "10OFF", "WELCOME20", "FIXED500")), 100 * i)
        for i in range(purchases)
    )
    return Schedule(buys, (), rng.choice(CURRENCIES))


def _clean_purchase(index: int) -> tuple[bool, int]:
    world = run(fair_weather(index))
    return world.agent.purchases["p1"].status == "bought", len(check_world(world))


def _clean_over_http(indexes: range) -> list[tuple[int, int]]:
    """Five purchases at a time through the four processes. Twice real speed keeps every timeout
    near a second, so that a busy machine does not add faults of its own."""
    with Lab(speed=2) as lab:
        runs = [lab.run(fair_weather(PURCHASES + i, 5)) for i in indexes]
    return [(sum(s == "bought" for s in r.purchases.values()), len(r.violations) + (not r.settled)) for r in runs]


def check_clean(pool: ProcessPoolExecutor) -> Result:
    rows = list(pool.map(_clean_purchase, range(PURCHASES), chunksize=25))
    bought, broken = sum(b for b, _ in rows), sum(v for _, v in rows)
    with ThreadPoolExecutor(2) as labs:
        runs = [r for part in labs.map(_clean_over_http, (range(0, 10), range(10, 20))) for r in part]
    http_bought, http_broken = sum(b for b, _ in runs), sum(v for _, v in runs)
    ok = (bought, broken, http_bought, http_broken) == (PURCHASES, 0, HTTP_PURCHASES, 0)
    text = f"{bought}/{PURCHASES} bought, {broken} rules broken; over HTTP {http_bought}/{HTTP_PURCHASES} bought, {http_broken} broken"
    data = {"purchases": PURCHASES, "bought": bought, "rules_broken": broken}
    return ok, text, data | {"http_purchases": HTTP_PURCHASES, "http_bought": http_bought, "http_rules_broken": http_broken}


def check_bugs(pool: ProcessPoolExecutor) -> Result:
    found = [f for f in pool.map(find_and_shrink, [(BUG_SEED, bug, 1_500) for bug in BUGS]) if f]
    most = max((f["events_after"] for f in found), default=0)
    ok = len(found) == len(BUGS) == 15 and most <= MAX_EVENTS
    text = f"{len(found)}/{len(BUGS)} found, longest shrunk story {most} events (limit {MAX_EVENTS})"
    return ok, text, {"planted": len(BUGS), "found": len(found), "most_events": most, "bugs": found}


def check_replay(bugs: dict, out: Path) -> Result:
    """Twenty fresh Python processes, each with its own hash seed, replay every failure."""
    source = out / "planted_bugs.json"
    command = [sys.executable, "-m", "agentcart", "replay", str(source)]
    env = {k: v for k, v in os.environ.items() if k != "PYTHONHASHSEED"}

    def once(_: int) -> str:
        return subprocess.run(command, cwd=ROOT, env=env, check=True, capture_output=True, text=True).stdout

    with ThreadPoolExecutor(WORKERS) as pool:
        outputs = list(pool.map(once, range(REPLAYS)))
    rows = json.loads(outputs[0])
    fails = all(f["rule"] in r["first"]["rules"] and f["rule"] in r["shrunk"]["rules"] for f, r in zip(bugs["bugs"], rows, strict=True))
    same = outputs.count(outputs[0])
    text = f"{same}/{REPLAYS} identical replays of {len(rows)} failures, compared by hash of every message, signature and charge"
    return same == REPLAYS and fails and bool(rows), text, {"replays": REPLAYS, "identical": same, "failures": rows}


def check_verdicts(pool: ProcessPoolExecutor) -> Result:
    rows = list(pool.map(make_dispute, [(DISPUTE_SEED, i, CASES) for i in range(DISPUTES)], chunksize=5))
    agree = sum(r["agrees"] for r in rows)
    percent = round(100 * agree / DISPUTES, 2)
    misses = [r for r in rows if not r["agrees"]]
    by_mode = {m: [sum(r["agrees"] for r in rows if r["evidence"] == m), sum(r["evidence"] == m for r in rows)] for m in MODES}
    controls = list(pool.map(make_dispute, [(DISPUTE_SEED, i, CONTROLS) for i in range(CONTROLLED)], chunksize=5))
    accused = [r for r in controls if not r["agrees"]]
    text = f"{agree}/{DISPUTES} = {percent}% agree with the known truth (need {MIN_AGREEMENT}%), {len(misses)} misses"
    text += f"; {len(accused)} of {CONTROLLED} faultless runs blamed on someone"
    for miss in misses + accused:
        text += f"\n       miss: {miss['case']}, {miss['evidence']} evidence, truth {miss['truth']}, verdict {miss['verdict']}"
    data = {"seed": DISPUTE_SEED, "disputes": DISPUTES, "agree": agree, "agreement_pct": percent, "by_evidence": by_mode}
    data |= {"cases": dict(Counter(r["case"] for r in rows)), "misses": misses}
    data |= {"controls": CONTROLLED, "false_accusations": len(accused), "accused": accused}
    return percent >= MIN_AGREEMENT and len(accused) <= CONTROLLED * (100 - MIN_AGREEMENT) / 100, text, data


def check_conformance() -> Result:
    from conformance import measure

    try:
        r = measure()
    except Exception as error:  # a check that cannot run has failed, and the others still count
        return False, f"could not run: {type(error).__name__}: {error}", {"error": repr(error)}
    listed = r["passed"] + len(r["failures"]) + len(r["gaps"]) == r["tests"]
    text = f"{r['passed']}/{r['tests']} passed, {r['failed']} failed, {len(r['gaps'])} gaps listed with a reason"
    return r["failed"] == 0 and r["passed"] > 0 and listed, text, r


def check_exploration(count: int, needed: int) -> Result:
    tally = explore(EXPLORE_SEED, count)
    distinct, broke = len(tally.digests), len(tally.failures)
    unused = sorted({*NETWORK, *WORLD, "hostile"} - set(tally.kinds))
    text = f"{distinct} different schedules explored (need {needed}), {broke} broke a money rule in the reference system"
    text += f"; fault kinds never delivered: {', '.join(unused) or 'none'}"
    data = {
        "seed": EXPLORE_SEED, "schedules": tally.schedules, "distinct": distinct, "reference_failures": broke,
        "with_a_message_fault": tally.aimed, "every_message_fault_met_its_message": tally.all_met,
        "at_least_one_met_its_message": tally.some_met, "kinds_never_delivered": unused,
        "faults_delivered": dict(tally.kinds.most_common()), "purchase_outcomes": dict(tally.outcomes.most_common()),
        "failures": tally.failures[:20],
    }  # fmt: skip
    return distinct >= needed and broke == 0 and not unused, text, data


def write_pages(bugs: list[dict], folder: Path) -> None:
    """One page per failure, made from the signed records."""
    folder.mkdir(parents=True, exist_ok=True)
    for found in bugs:
        evidence = collect(run(Schedule.from_json(found["schedule"]), {found["bug"]}))
        page = render_html(evidence, f"Dispute: {found['rule'].replace('_', ' ')}")
        (folder / f"{found['bug']}.html").write_text(page + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fast", action="store_true")
    fast = parser.parse_args().fast
    out = ROOT / ".cache" / "fast-results" if fast else ROOT / "results"
    out.mkdir(parents=True, exist_ok=True)
    started, results, failed = time.monotonic(), {}, 0

    def report(number: int, name: str, file: str, result: Result) -> dict:
        nonlocal failed
        ok, text, data = result
        failed += not ok
        (out / file).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
        results[number] = {"check": name, "measured": text, "pass": ok, "file": file}
        print(f"[{'PASS' if ok else 'FAIL'}] {number}. {name}: {text}", flush=True)
        return data

    with ProcessPoolExecutor(WORKERS) as pool:
        report(1, "Fault-free purchases", "clean_purchases.json", check_clean(pool))
        bugs = report(2, "Planted bugs", "planted_bugs.json", check_bugs(pool))
        write_pages(bugs["bugs"], out / "timelines")
        report(3, "Same seed, same failure", "replay.json", check_replay(bugs, out))
        report(4, "Fault verdict", "verdicts.json", check_verdicts(pool))
    if fast:
        print("[ -- ] 5. Official conformance suite: not run in fast mode")
        report(6, "Exploration (fast: 1,000)", "exploration.json", check_exploration(FAST_SCHEDULES, 1_000))
    else:
        with ThreadPoolExecutor(1) as side:  # the suite mostly waits, so it runs beside the search
            suite = side.submit(check_conformance)
            search = check_exploration(SCHEDULES, 50_000)
            report(5, "Official conformance suite", "conformance.json", suite.result())
        report(6, "Exploration", "exploration.json", search)
    summary = {"mode": "fast" if fast else "full", "versions": versions.as_dict(), "checks": results}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
    passed = len(results) - failed
    print(f"{passed} of {len(results)} checks passed in {time.monotonic() - started:.0f} s. Details in {out.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
