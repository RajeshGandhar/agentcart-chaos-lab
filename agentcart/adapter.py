"""Check any UCP shop that has a test endpoint, from the outside. Copies on this machine only.

    python -m agentcart.adapter target.json --seed 1 --stories 60

The target file names the shop's address, one item, and the test cards it accepts and refuses.
Losing a reply looks the same to a shop as a client that asks again, so the faults here are made
by the client: repeats, repeats at the same moment, second attempts under a new key, cancels and
edits that race a payment, and declined cards.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from .faults import Buy, Event, Schedule
from .net import free_ports, listen, send
from .runtime import dumps
from .shrink import shrink

STEPS = ("pay", "pay_new_key", "bad_card", "cancel", "edit")
ADDRESS = {
    "id": "dest_1", "full_name": "Test Buyer", "street_address": "1 Example Street", "address_locality": "Springfield",
    "address_region": "IL", "postal_code": "62704", "address_country": "US",
}  # fmt: skip


class NotLocal(ValueError):
    """The target is not on this machine."""


def require_local(url: str) -> None:
    """Refuse any address that is not loopback. There is no switch to turn this off.

    Names are not looked up, because a name can point here now and somewhere else a moment later.
    """
    parts = urlsplit(url)
    try:
        local = parts.hostname == "localhost" or ip_address(parts.hostname or "").is_loopback
    except ValueError:
        local = False
    if parts.scheme != "http" or not local:
        raise NotLocal(f"{url} is not http://localhost or a loopback address. Run a local copy of the shop and check that.")


@dataclass
class Target:
    name: str
    url: str
    item: str
    good_card: dict  # a payment instrument the shop accepts in test mode
    bad_card: dict  # one it declines
    ledger_url: str = ""  # optional: GET returns {"charges": [{"checkout_id", "amount"}, ...]}

    def __post_init__(self) -> None:
        for url in filter(None, (self.url, self.ledger_url)):
            require_local(url)


@dataclass
class Report:
    target: str
    ucp_version: str
    stories: int = 0
    requests: int = 0
    orders: int = 0  # stories in which the shop confirmed an order
    sees_ledger: bool = False
    findings: list[dict] = field(default_factory=list)


class Checker:
    def __init__(self, target: Target) -> None:
        self.target, self.requests, self._count = target, 0, threading.Lock()
        self.got_order = False  # in the last story played
        profile = self._send("GET", f"{target.url}/.well-known/ucp", None, {})[1]
        self.version = profile["ucp"]["version"]
        service = next(s for s in profile["ucp"]["services"]["dev.ucp.shopping"] if s["transport"] == "rest")
        self.endpoint = service["endpoint"].rstrip("/")
        require_local(self.endpoint)
        port = free_ports(1)[0]
        capabilities = {
            name: [{"version": self.version}] for name in profile["ucp"]["capabilities"] if "ap2_mandate" not in name
        }
        self.profile = dumps({"ucp": {"version": self.version, "services": {}, "capabilities": capabilities, "payment_handlers": {}}})
        self.server = listen(self, port)
        self.agent = f'profile="http://127.0.0.1:{port}/profile.json"'

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def serve(self, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
        return 200, {"content-type": "application/json"}, self.profile

    def _send(self, method: str, url: str, body: dict | None, headers: dict) -> tuple[int, dict]:
        with self._count:
            self.requests += 1
        data = dumps(body) if body is not None else b""
        answer = send(url, method, data, headers | {"content-type": "application/json"}, 30)
        if answer is None:
            return 0, {}
        try:
            found = json.loads(answer[2])
        except ValueError:
            found = {}
        return answer[0], found if isinstance(found, dict) else {}

    def ask(self, method: str, path: str, body: dict | None = None, key: str = "") -> tuple[int, dict]:
        headers = {"ucp-agent": self.agent, "idempotency-key": key or str(uuid.uuid4()), "request-id": str(uuid.uuid4())}
        return self._send(method, self.endpoint + path, body, headers)

    # --- one story ----------------------------------------------------------------------------

    def new_checkout(self, quantity: int) -> dict:
        """Create a checkout and make it ready to pay: buyer, address, delivery option."""
        body: dict = {
            "line_items": [{"item": {"id": self.target.item}, "quantity": quantity}],
            "buyer": {"first_name": "Test", "last_name": "Buyer", "email": "buyer@example.com"},
        }
        status, made = self.ask("POST", "/checkout-sessions", body)
        if status not in (200, 201) or "id" not in made:
            raise RuntimeError(f"The shop did not create a checkout: {status} {json.dumps(made)[:300]}")
        lines = [line["id"] for line in made["line_items"]]
        for line, sent in zip(made["line_items"], body["line_items"], strict=True):
            sent["id"] = line["id"]
        method = {
            "id": "method_1", "type": "shipping", "line_item_ids": lines, "destinations": [ADDRESS],
            "selected_destination_id": ADDRESS["id"],
        }  # fmt: skip
        body["fulfillment"] = {"methods": [method]}
        _, made = self.ask("PUT", f"/checkout-sessions/{made['id']}", body)
        groups = ((made.get("fulfillment") or {}).get("methods") or [{}])[0].get("groups") or []
        if groups:
            method["groups"] = [
                {"id": g["id"], "line_item_ids": g["line_item_ids"], "selected_option_id": g["options"][-1]["id"]} for g in groups
            ]
            _, made = self.ask("PUT", f"/checkout-sessions/{made['id']}", body)
        return made | {"_body": body}

    def play(self, story: Schedule) -> dict[str, str]:
        """Run one story on a fresh checkout and return {broken rule: what was seen}."""
        quote = self.new_checkout(story.buys[0].quantity)
        path, key, replies = f"/checkout-sessions/{quote['id']}", str(uuid.uuid4()), []

        def step(event: Event) -> tuple[str, int, dict]:
            if event.kind == "cancel":
                return (event.kind, *self.ask("POST", f"{path}/cancel", {}))
            if event.kind == "edit":
                body = json.loads(json.dumps(quote["_body"]))
                body["line_items"][0]["quantity"] += 1
                return (event.kind, *self.ask("PUT", path, body))
            card = self.target.bad_card if event.kind == "bad_card" else self.target.good_card
            body = {"payment": {"instruments": [card]}, "risk_signals": {}}
            return (event.kind, *self.ask("POST", f"{path}/complete", body, key if event.kind == "pay" else ""))

        batches: list[list[Event]] = []
        for event in story.events:
            if event.value == "same moment" and batches:
                batches[-1].append(event)
            else:
                batches.append([event])
        for batch in batches:
            with ThreadPoolExecutor(len(batch)) as pool:
                replies += pool.map(step, batch)
        return self._judge(quote, path, replies)

    def _judge(self, quote: dict, path: str, replies: list[tuple[str, int, dict]]) -> dict[str, str]:
        final = self.ask("GET", path)[1]
        said = [r for _, status, r in replies if status == 200] + [final]
        orders = {r["order"]["id"]: r for r in said if (r.get("order") or {}).get("id")}
        self.got_order = bool(orders)
        quotes = {_total(quote)} | {_total(r) for kind, status, r in replies if kind == "edit" and status == 200}
        found: dict[str, str] = {}
        if len(orders) > 1:
            found["charged_twice"] = f"{len(orders)} different orders for one checkout"
        for order_id, checkout in orders.items():
            status, order = self.ask("GET", f"/orders/{order_id}")
            if status != 200:
                found["order_without_payment"] = f"order {order_id} was confirmed and then answered {status}"
            elif _total(order) not in quotes or _total(checkout) not in quotes:
                found["over_mandate"] = f"quoted {sorted(quotes)}, order says {_total(order)}"
        paid = any(kind.startswith("pay") for kind, _, _ in replies)
        if orders and not paid:
            found["order_without_payment"] = "an order although every card was declined"
        if orders and final.get("status") == "canceled":
            found["payment_without_order"] = "the checkout is canceled and its order still stands"
        if self.target.ledger_url:
            found |= self._judge_ledger(quote["id"], orders)
        return found

    def _judge_ledger(self, checkout_id: str, orders: dict[str, dict]) -> dict[str, str]:
        rows = self._send("GET", self.target.ledger_url, None, {})[1].get("charges", [])
        amounts = [r["amount"] for r in rows if r["checkout_id"] == checkout_id]
        if len(amounts) > 1:
            return {"charged_twice": f"{len(amounts)} charges for one checkout: {amounts}"}
        if orders and not amounts:
            return {"order_without_payment": "an order and no charge"}
        if amounts and not orders:
            return {"payment_without_order": f"a charge of {amounts[0]} and no order"}
        if amounts and amounts[0] != _total(next(iter(orders.values()))):
            return {"over_mandate": f"charged {amounts[0]}, order says {_total(next(iter(orders.values())))}"}
        return {}


def _total(resource: dict) -> int | None:
    return next((t["amount"] for t in resource.get("totals") or () if t["type"] == "total"), None)


def random_story(rng: random.Random) -> Schedule:
    events = tuple(
        Event(rng.choices(STEPS, (5, 2, 2, 2, 1))[0], "", rng.choice(("next", "same moment"))) for _ in range(rng.randint(1, 6))
    )
    return Schedule((Buy("p1", quantity=rng.choice((1, 2, 3))),), events)


def check_shop(target: Target, seed: int = 1, stories: int = 60) -> Report:
    """Play seeded stories against a shop. Each broken rule is shrunk and reported once."""
    checker = Checker(target)
    report = Report(target.name, checker.version, sees_ledger=bool(target.ledger_url))
    try:
        for index in range(stories):
            story = random_story(random.Random(f"adapter/{seed}/{index}"))
            broken = checker.play(story)
            report.orders += checker.got_order
            for rule, seen in broken.items():
                if rule in {f["rule"] for f in report.findings}:
                    continue
                # Steps at the same moment depend on timing, so a smaller story gets three tries.
                small, _ = shrink(story, lambda s, r=rule: any(r in checker.play(s) for _ in range(3)))
                report.findings.append(
                    {"rule": rule, "seen": seen, "story_number": index, "events": len(small), "story": small.to_json()}
                )
            report.stories += 1
    finally:
        checker.close()
    report.requests = checker.requests
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path, help="JSON file with the fields of Target")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--stories", type=int, default=60)
    args = parser.parse_args()
    try:
        target = Target(**json.loads(args.target.read_text(encoding="utf-8")))
    except NotLocal as error:
        print(error, file=sys.stderr)
        return 2
    report = check_shop(target, args.seed, args.stories)
    print(json.dumps(report.__dict__, indent=2))
    if not report.orders:
        print("No order was ever confirmed, so this run proves nothing. Check `item` and `good_card`.", file=sys.stderr)
        return 3
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main())
