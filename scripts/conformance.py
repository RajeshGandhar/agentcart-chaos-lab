"""Check the reference shop with the official UCP conformance suite at the pinned commit.

Fetches the suite into .cache/ the first time (needs git and a network connection), starts the
shop and the provider as processes, runs the suite unchanged and writes results/conformance.json.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from common import CACHE, ROOT, fetch, free_ports, save, storefront

from agentcart.versions import CONFORMANCE_COMMIT, CONFORMANCE_REPO, UCP_VERSION

WORK = CACHE / "conformance-run"
FLOWER_SHOP = Path("shopping") / "fixtures" / "flower_shop"
# Each test waits on servers of its own, so the parts run side by side without loading the CPU.
SHARDS = (
    "core,common",
    "shopping.checkout.lifecycle_test",
    "shopping.checkout.idempotency_test,shopping.checkout.business_logic_test",
    "shopping.checkout.totals_test,shopping.checkout.field_ownership_test",
    "shopping.fulfillment.fulfillment_test",
    "shopping.fulfillment.structure_test,shopping.discount.discount_test",
    "shopping.discount.semantics_test,shopping.order.order_test",
    "shopping.order.webhook_test,shopping.order.simulation_url_security_test",
    "shopping.order.webhook_structure_test",
    "shopping.validation.validation_test",
    "shopping.catalog.catalog_test,shopping.catalog.mcp_test",
    None,  # every other shopping module, so that a new one is never left out
)


def shard_names(suite: Path) -> list[str]:
    sys.path.insert(0, str(suite))
    from runner import SUITE_REGISTRY

    named = {m for shard in SHARDS if shard for m in shard.split(",")}
    rest = [m for m in SUITE_REGISTRY["shopping"] if m not in named]
    return [shard or ",".join(rest) for shard in SHARDS]


def write_input(suite: Path, work: Path) -> Path:
    """The suite's own sample input, aimed at the UCP version this shop implements."""
    data = json.loads((suite / FLOWER_SHOP / "conformance_input.json").read_text(encoding="utf-8"))
    data |= {"ucp_version": UCP_VERSION, "allow_unreachable_urls": []}
    path = work / "conformance_input.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def run_suite(suite: Path, work: Path, shop: str, secret: str) -> list[tuple[Path, Path]]:
    """Run every part of the suite at the same time. Returns (outcomes, log) for each part."""
    given, names = write_input(suite, work), shard_names(suite)
    ports, jobs = free_ports(2 * len(names)), []
    for i, modules in enumerate(names):
        out, log = work / f"part{i}.json", work / f"part{i}.log"
        out.unlink(missing_ok=True)
        command = [
            sys.executable, str(ROOT / "scripts" / "suite_shard.py"), str(suite), str(out), "--suite", modules, "--verbose",
            "--server_url", shop, "--conformance_input", str(given), "--simulation_secret", secret,
            "--mock_webhook_port", str(ports[2 * i]), "--mock_agent_port", str(ports[2 * i + 1]),
        ]  # fmt: skip
        with log.open("w", encoding="utf-8") as file:
            jobs.append((subprocess.Popen(command, cwd=suite, stdout=file, stderr=subprocess.STDOUT), out, log))
    for job, _, _ in jobs:
        job.wait(timeout=600)
    return [(out, log) for _, out, log in jobs]


def measure(*bugs: str) -> dict:
    """Run the whole suite against the reference shop, optionally with planted bugs."""
    suite = fetch(CONFORMANCE_REPO, CONFORMANCE_COMMIT, "conformance")
    work = WORK / ("-".join(bugs) or "reference")
    work.mkdir(parents=True, exist_ok=True)
    secret, started = secrets.token_hex(8), time.monotonic()
    with storefront(suite / FLOWER_SHOP, secret, bugs) as url:
        parts = run_suite(suite, work, url["shop"], secret)
    outcomes: dict[str, dict] = {}
    broken = 0
    for out, log in parts:
        if not out.exists():
            raise SystemExit(f"A part of the suite did not finish. See {log}")
        part = json.loads(out.read_text(encoding="utf-8"))
        outcomes |= part["outcomes"]
        broken += part["fixture_errors"]
    counts = Counter(o["status"] for o in outcomes.values())
    return {
        "suite_commit": CONFORMANCE_COMMIT,
        "ucp_version": UCP_VERSION,
        "tests": len(outcomes),
        "passed": counts["passed"],
        "failed": counts["failed"] + counts["error"] + broken,
        "skipped": counts["skipped"],
        "not_applicable": counts["not_applicable"],
        "seconds": round(time.monotonic() - started, 1),
        "failures": {n: o for n, o in sorted(outcomes.items()) if o["status"] in ("failed", "error")},
        "gaps": {n: f"{o['category'] or 'not_applicable'}: {o['detail']}" for n, o in sorted(outcomes.items())
                 if o["status"] in ("skipped", "not_applicable")},
        "passes": sorted(n for n, o in outcomes.items() if o["status"] == "passed"),
    }  # fmt: skip


def main() -> int:
    result = measure()
    save("conformance.json", result)
    print({k: result[k] for k in ("tests", "passed", "failed", "skipped", "not_applicable", "seconds")})
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
