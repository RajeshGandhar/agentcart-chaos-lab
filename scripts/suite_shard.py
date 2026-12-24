"""Run part of the official suite, unchanged, and save each test's outcome as JSON.

    python suite_shard.py SUITE_FOLDER OUT.json <options of the suite's own runner.py>
"""

import dataclasses
import json
import sys
import unittest
from pathlib import Path

suite, out, *options = sys.argv[1:]
sys.path.insert(0, suite)
import runner  # noqa: E402 - the suite's own runner

results = []
run = unittest.TextTestRunner.run


def remember(self, test):  # noqa: ANN001, ANN201
    results.append(run(self, test))
    return results[-1]


unittest.TextTestRunner.run = remember
code = runner.main(options)
outcomes = {name: dataclasses.asdict(o) for r in results for name, o in r.outcomes.items()}
fixture_errors = sum(r.fixture_errors for r in results)
Path(out).write_text(json.dumps({"exit": code, "fixture_errors": fixture_errors, "outcomes": outcomes}), encoding="utf-8")
sys.exit(code)
