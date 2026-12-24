"""Point the adapter at three local shops: the reference, a broken reference, and the official UCP sample.

Writes results/adapter.json. Needs `pip install -r requirements-samples.txt` for the sample shop.
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from common import CACHE, fetch, free_ports, git, running, save, storefront

from agentcart.adapter import Report, Target, check_shop
from agentcart.versions import CONFORMANCE_COMMIT, CONFORMANCE_REPO, SAMPLES_COMMIT, SAMPLES_REPO

STORIES = 60


def card(token: str) -> dict:
    return {
        "id": "instr_1",
        "handler_id": "mock_payment_handler",
        "type": "card",
        "display": {"brand": "Visa", "last_digits": "1234"},
        "credential": {"type": "token", "token": token},
    }


def check(name: str, shop: str, ledger: str = "") -> Report:
    target = Target(name, shop, "bouquet_roses", card("success_token"), card("fail_token"), ledger)
    return check_shop(target, seed=1, stories=STORIES)


def reference(data: Path, name: str, *bugs: str) -> Report:
    with storefront(data, bugs=bugs) as url:
        return check(name, url["shop"], f"{url['psp']}/_test/ledger")


def official_sample(repo: Path) -> Report:
    server, work = repo / "rest" / "python" / "server", CACHE / "samples-run"
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("*.db*"):
        old.unlink()
    databases = [f"--products_db_path={work / 'products.db'}", f"--transactions_db_path={work / 'transactions.db'}"]
    port = free_ports(1)[0]
    data = f"--data_dir={repo / 'rest' / 'python' / 'test_data' / 'flower_shop'}"
    subprocess.run([sys.executable, "import_csv.py", *databases, data], cwd=server, check=True, capture_output=True)
    command = [sys.executable, "server.py", *databases, f"--port={port}", "--allow_insecure_profile_urls"]
    url = f"http://127.0.0.1:{port}"
    with running(command, ready=(f"{url}/.well-known/ucp",), cwd=server, log=work / "server.log"):
        return check("official UCP sample shop (Python)", url)


def main() -> int:
    suite = fetch(CONFORMANCE_REPO, CONFORMANCE_COMMIT, "conformance")
    samples = fetch(SAMPLES_REPO, SAMPLES_COMMIT, "samples")
    data = suite / "shopping" / "fixtures" / "flower_shop"
    with ThreadPoolExecutor(3) as pool:
        jobs = [
            pool.submit(reference, data, "reference shop"),
            pool.submit(reference, data, "reference shop with shop_repeats_complete", "shop_repeats_complete"),
            pool.submit(official_sample, samples),
        ]
        reports = [asdict(job.result()) for job in jobs]
    save("adapter.json", {"samples_commit": git("-C", str(samples), "rev-parse", "HEAD"), "reports": reports})
    for r in reports:
        print(f"{r['target']}: {r['stories']} stories, {r['orders']} with an order, {r['requests']} requests")
        for f in r["findings"]:
            print("   ", f["rule"], "|", f["seen"], "|", f["events"], "events", f["story"]["events"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
