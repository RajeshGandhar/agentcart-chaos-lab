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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agentcart.net import control, free_ports, send  # noqa: E402
from agentcart.versions import CONFORMANCE_COMMIT, CONFORMANCE_REPO, UCP_VERSION  # noqa: E402

CACHE = ROOT / ".cache" / "conformance"
WORK = ROOT / ".cache" / "conformance-run"
OUT = ROOT / "results" / "conformance.json"
FIXTURES = CACHE / "shopping" / "fixtures" / "flower_shop"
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


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def fetch_suite() -> None:
    if not (CACHE / ".git").exists():
        git("clone", "--quiet", CONFORMANCE_REPO, str(CACHE))
    if git("-C", str(CACHE), "rev-parse", "HEAD") != CONFORMANCE_COMMIT:
        git("-C", str(CACHE), "fetch", "--quiet", "origin")
        git("-C", str(CACHE), "checkout", "--quiet", CONFORMANCE_COMMIT)
    if git("-C", str(CACHE), "status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(f"{CACHE} has local changes. The suite must run unmodified.")


def shard_names() -> list[str]:
    sys.path.insert(0, str(CACHE))
    from runner import SUITE_REGISTRY

    named = {m for shard in SHARDS if shard for m in shard.split(",")}
    rest = [m for m in SUITE_REGISTRY["shopping"] if m not in named]
    return [shard or ",".join(rest) for shard in SHARDS]


def write_input() -> Path:
    """The suite's own sample input, aimed at the UCP version this shop implements."""
    data = json.loads((FIXTURES / "conformance_input.json").read_text(encoding="utf-8"))
    data |= {"ucp_version": UCP_VERSION, "allow_unreachable_urls": []}
    path = WORK / "conformance_input.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def main() -> int:
    fetch_suite()
    WORK.mkdir(parents=True, exist_ok=True)
    given, secret = write_input(), secrets.token_hex(8)
    shop, psp, hub, *ports = free_ports(3 + 2 * len(SHARDS))
    url = {n: f"http://127.0.0.1:{p}" for n, p in (("shop", shop), ("psp", psp), ("hub", hub))}
    module = [sys.executable, "-m"]
    commands = [
        [*module, "agentcart.net", "proxy", "--port", str(hub), "--speed", "10", "--peer", f"psp={url['psp']}"],
        [*module, "agentcart.net", "psp", "--port", str(psp), "--hub", url["hub"], "--speed", "10"],
        [*module, "agentcart.storefront", "--port", str(shop), "--hub", url["hub"], "--data", str(FIXTURES), "--secret", secret],
    ]
    servers = [subprocess.Popen(c, cwd=ROOT) for c in commands]
    started = time.monotonic()
    try:
        for _ in range(200):
            if all(send(f"{u}/_test/log", "POST", b"{}", {}, 1) for u in url.values()):
                break
            time.sleep(0.05)
        control(url["psp"], "reset", {"psp_options": {"test_cards": True}})
        jobs = []
        for i, names in enumerate(shard_names()):
            out, log = WORK / f"shard{i}.json", WORK / f"shard{i}.log"
            out.unlink(missing_ok=True)
            command = [
                sys.executable, str(ROOT / "scripts" / "suite_shard.py"), str(CACHE), str(out), "--suite", names, "--verbose",
                "--server_url", url["shop"], "--conformance_input", str(given), "--simulation_secret", secret,
                "--mock_webhook_port", str(ports[2 * i]), "--mock_agent_port", str(ports[2 * i + 1]),
            ]  # fmt: skip
            with log.open("w", encoding="utf-8") as file:
                jobs.append((subprocess.Popen(command, cwd=CACHE, stdout=file, stderr=subprocess.STDOUT), out, log))
        for job, _, _ in jobs:
            job.wait(timeout=600)
    finally:
        for server in servers:
            server.terminate()
    outcomes: dict[str, dict] = {}
    broken = 0
    for _, out, log in jobs:
        if not out.exists():
            raise SystemExit(f"A part of the suite did not finish. See {log}")
        part = json.loads(out.read_text(encoding="utf-8"))
        outcomes |= part["outcomes"]
        broken += part["fixture_errors"]
    counts = Counter(o["status"] for o in outcomes.values())
    result = {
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
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print({k: result[k] for k in ("tests", "passed", "failed", "skipped", "not_applicable", "seconds")})
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
