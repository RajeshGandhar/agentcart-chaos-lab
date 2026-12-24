"""Command line.

python -m agentcart bugs                       list the planted bugs
python -m agentcart find BUG [--seed 7]        search for a failure, shrink it, print its one-page story
python -m agentcart explore [--bug BUG] [--seed 1] [--count 1000]
python -m agentcart replay FILE                replay the stories of a results file and print their fingerprints
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bugs import BUGS
from .evidence import collect
from .explore import explore, find_and_shrink, schedule_for
from .faults import Schedule
from .rules import check_world
from .sim import run
from .timeline import render_html, render_text


def replay(found: dict) -> dict:
    """Play a found failure twice: as the seed first produced it, and shrunk."""
    out = {"bug": found["bug"]}
    first = schedule_for(found["seed"], found["schedules_tried"] - 1)
    for name, schedule in (("first", first), ("shrunk", Schedule.from_json(found["schedule"]))):
        world = run(schedule, {found["bug"]})
        out[name] = {"rules": sorted({v.rule for v in check_world(world)}), "fingerprint": world.fingerprint()}
    return out


def find(bug: str, seed: int, page: Path | None) -> int:
    found = find_and_shrink((seed, bug, 5_000))
    if found is None:
        print(f"{bug}: no failure in 5,000 schedules")
        return 1
    evidence = collect(run(Schedule.from_json(found["schedule"]), {bug}))
    print(f"{BUGS.get(bug, bug)}")
    print(f"Found at schedule {found['schedules_tried']}, shrunk from {found['events_before']} events to {found['events_after']}:")
    for event in found["schedule"]["events"]:
        print("  ", *event)
    print()
    print(render_text(evidence))
    if page:
        page.write_text(render_html(evidence, "Who broke which rule"), encoding="utf-8")
        print(f"\nPage written to {page}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentcart", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bugs")
    one = commands.add_parser("find")
    one.add_argument("bug")
    one.add_argument("--seed", type=int, default=7)
    one.add_argument("--html", type=Path)
    many = commands.add_parser("explore")
    many.add_argument("--bug", action="append", default=[])
    many.add_argument("--seed", type=int, default=1)
    many.add_argument("--count", type=int, default=1_000)
    commands.add_parser("replay").add_argument("file", type=Path)
    args = parser.parse_args()
    if args.command == "bugs":
        for name, text in BUGS.items():
            print(f"{name:30} {text}")
    elif args.command == "find":
        return find(args.bug, args.seed, args.html)
    elif args.command == "replay":
        rows = json.loads(args.file.read_text(encoding="utf-8"))["bugs"]
        print(json.dumps([replay(row) for row in rows]))
    else:
        tally = explore(args.seed, args.count, frozenset(args.bug))
        print(f"{tally.schedules} schedules, {len(tally.failures)} broke a money rule: {dict(tally.violations)}")
        for index, rules, schedule in tally.failures[:5]:
            print(index, rules, json.dumps(schedule))
        return 1 if tally.failures else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
