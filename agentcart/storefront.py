"""The reference shop as any UCP platform sees it. The official conformance suite runs against this.

It is the same Shop with the parts the chaos lab does not need: a discovery profile, version
negotiation, delivery options, buyer details, test cards and webhooks to the platform's URL.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .crypto import make_key, sha256_b64u, sign_message
from .mandates import MandateError
from .net import Clock, Host, listen, send
from .runtime import Call, Reply, Request, Task, dumps
from .shop import (
    CHECKOUT_CAPABILITY,
    DISCOUNT_CAPABILITY,
    HANDLER_ID,
    ORDER_CAPABILITY,
    PAYMENT_HANDLER,
    SEARCH_CAPABILITY,
    Product,
    Shop,
    ShopError,
)
from .versions import AP2_CAPABILITY, UCP_VERSION

FULFILLMENT_CAPABILITY = "dev.ucp.shopping.fulfillment"
CONSENT_CAPABILITY = "dev.ucp.shopping.buyer_consent"
LOCAL = ("localhost", "127.0.0.1")
FREE_SHIPPING_FROM = 10_000
SHIPS_FREE = {"bouquet_roses"}
CONSENT_PURPOSE = "test.agentcart.marketing"
BUYER_FIELDS = ("first_name", "last_name", "email", "phone_number")
ADDRESS_FIELDS = (
    "id", "type", "first_name", "last_name", "full_name", "phone_number", "street_address", "extended_address",
    "address_locality", "address_region", "address_country", "postal_code",
)  # fmt: skip

SPEC_PAGES = {
    CHECKOUT_CAPABILITY: ("shopping/checkout", "shopping/checkout", None),
    ORDER_CAPABILITY: ("shopping/order", "shopping/order", None),
    SEARCH_CAPABILITY: ("shopping/catalog/search", "shopping/catalog_search", None),
    DISCOUNT_CAPABILITY: ("shopping/extensions/discount", "shopping/discount", CHECKOUT_CAPABILITY),
    FULFILLMENT_CAPABILITY: ("shopping/extensions/fulfillment", "shopping/fulfillment", CHECKOUT_CAPABILITY),
    CONSENT_CAPABILITY: ("shopping/extensions/buyer-consent", "shopping/buyer_consent", CHECKOUT_CAPABILITY),
    AP2_CAPABILITY: ("payment/extensions/ap2-mandates", "common/payment_ap2_mandate", CHECKOUT_CAPABILITY),
}


def discovery_profile(endpoint: str) -> dict:
    root = f"https://ucp.dev/{UCP_VERSION}"
    capabilities = {}
    for name, (page, schema, parent) in SPEC_PAGES.items():
        entry = {"version": UCP_VERSION, "spec": f"{root}/specification/{page}", "schema": f"{root}/schemas/{schema}.json"}
        capabilities[name] = [entry | ({"extends": parent} if parent else {})]
    service = {
        "version": UCP_VERSION,
        "spec": f"{root}/specification/overview",
        "transport": "rest",
        "endpoint": endpoint,
        "schema": f"{root}/services/shopping/rest.openapi.json",
    }
    ucp = {
        "version": UCP_VERSION,
        "services": {"dev.ucp.shopping": [service]},
        "capabilities": capabilities,
        "payment_handlers": {PAYMENT_HANDLER: [{"id": HANDLER_ID, "version": UCP_VERSION}]},
    }
    return {"ucp": ucp, "keys": [make_key("shop", False).jwk]}


class Storefront(Shop):
    """The reference shop plus delivery, buyer details and test cards."""

    def _ucp(self, *names: str) -> dict:
        default = (CHECKOUT_CAPABILITY, DISCOUNT_CAPABILITY, FULFILLMENT_CAPABILITY, CONSENT_CAPABILITY, AP2_CAPABILITY)
        return super()._ucp(*(names or default))

    def _apply(self, session: dict, body: dict) -> None:
        for i, line in enumerate(body.get("line_items") or []):
            product, quantity = self.products.get((line.get("item") or {}).get("id")), line.get("quantity", 1)
            if product and type(quantity) is int and quantity > product.stock - self.reserved.get(product.sku, 0):
                raise ShopError(400, "out_of_stock", f"Not enough stock of {product.sku}.", path=f"$.line_items[{i}]")
        session["buyer"] = self._buyer(body.get("buyer"), session.get("buyer"))
        session["fulfillment_asked"] = (body.get("fulfillment") or {}).get("methods") or []
        super()._apply(session, body)
        if self._chosen(session) is None:
            session["status"] = "incomplete"
            session["messages"].append(
                {
                    "type": "error",
                    "code": "missing",
                    "content": "Choose a shipping address and a delivery option.",
                    "severity": "recoverable",
                    "path": "$.fulfillment",
                }
            )

    def _buyer(self, given: dict | None, before: dict | None) -> dict | None:
        """Keep the known fields, and a consent choice only for the purpose this shop asks about."""
        if not given:
            return None
        choice = {"granted": False, "source": "business"}
        choice |= {k: v for k, v in ((before or {}).get("consent") or {}).get(CONSENT_PURPOSE, {}).items() if k in choice}
        said = (given.get("consent") or {}).get(CONSENT_PURPOSE) or {}
        if said.get("source") == "platform" and isinstance(said.get("granted"), bool):
            choice = {"granted": said["granted"], "source": "platform"}
        choice["description"] = "Email me about offers."
        return {k: given[k] for k in BUYER_FIELDS if given.get(k)} | {"consent": {CONSENT_PURPOSE: choice}}

    # --- delivery ---------------------------------------------------------------------------

    def _quote(self, session: dict) -> None:
        super()._quote(session)
        session["fulfillment"] = [self._method(session, i, m) for i, m in enumerate(session["fulfillment_asked"], 1)]
        chosen = self._chosen(session)
        if chosen:
            cost = chosen["totals"][0]["amount"]
            total = session["totals"].pop()
            session["totals"] += [
                {"type": "fulfillment", "amount": cost},
                {"type": "total", "amount": total["amount"] + cost},
            ]

    def _method(self, session: dict, number: int, asked: dict) -> dict:
        lines = [f"li_{i}" for i in range(1, len(session["lines"]) + 1)]
        method = {"id": asked.get("id") or f"method_{number}", "type": asked.get("type", "shipping"), "line_item_ids": lines}
        places = []
        for i, place in enumerate(asked.get("destinations") or [], 1):
            kept = {k: place[k] for k in ADDRESS_FIELDS if place.get(k)}
            places.append({"id": f"dest_{i}"} | kept)
        if places:
            method["destinations"] = places
        place = next((p for p in places if p["id"] == asked.get("selected_destination_id")), None)
        if place:
            options = self._options(session, place)
            wanted = ((asked.get("groups") or [{}])[0] or {}).get("selected_option_id")
            group = {"id": "group_1", "line_item_ids": lines, "options": options}
            if any(o["id"] == wanted for o in options):
                group["selected_option_id"] = wanted
            method |= {"selected_destination_id": place["id"], "groups": [group]}
        return method

    def _options(self, session: dict, place: dict) -> list[dict]:
        free = session["totals"][0]["amount"] >= FREE_SHIPPING_FROM or any(s in SHIPS_FREE for s, _ in session["wanted"])
        home = place.get("address_country") == "US"
        rates = [
            ("std-ship", "Standard Shipping", 0 if free else 500),
            ("exp-ship-us", "Express Shipping", 1_500) if home else ("exp-ship-intl", "International Express", 2_500),
        ]
        return [{"id": i, "title": title, "totals": [{"type": "total", "amount": cost}]} for i, title, cost in rates]

    def _chosen(self, session: dict) -> dict | None:
        for method in session["fulfillment"]:
            for group in method.get("groups", ()):
                return next((o for o in group["options"] if o["id"] == group.get("selected_option_id")), None)
        return None

    def _extras(self, session: dict) -> dict:
        extras = super()._extras(session)
        if session["buyer"]:
            extras["buyer"] = session["buyer"]
        if session["fulfillment"]:
            extras["fulfillment"] = {"methods": session["fulfillment"]}
        return extras

    # --- payment and order ---------------------------------------------------------------------

    def _checked_attempt(self, request: Request, session: dict, repeat: bool) -> dict:
        if request.ap2:
            attempt = super()._checked_attempt(request, session, repeat)
        else:
            attempt = self._card_attempt(request.body, session)
        if self._chosen(session) is None:
            raise MandateError("missing", "Choose a shipping address and a delivery option.")
        return attempt

    def _card_attempt(self, body: dict, session: dict) -> dict:
        """Without AP2 a platform pays with a test card. No mandate limits such a charge."""
        instruments = (body.get("payment") or {}).get("instruments") or [{}]
        credential = instruments[0].get("credential") or {}
        card = str(credential.get("token") or credential.get("number") or "")
        if instruments[0].get("handler_id") != HANDLER_ID or not card:
            raise MandateError("payment_failed", "Pay with the test card handler.")
        return {
            "ref": sha256_b64u(card),
            "transaction_id": session["id"],
            "amount": session["totals"][-1]["amount"],
            "payment": {"test_card": card},
            "checkout_mandate": "",
        }

    def _confirm(self, session: dict, attempt: dict, charge: dict | None) -> None:
        super()._confirm(session, attempt, charge)
        lines = [{"id": f"li_{i}", "quantity": line["quantity"]} for i, line in enumerate(session["lines"], 1)]
        method, option = session["fulfillment"][0], self._chosen(session)
        place = next(p for p in method["destinations"] if p["id"] == method["selected_destination_id"])
        self.orders[session["order"]]["expectations"] = [
            {
                "id": "exp_1",
                "line_items": lines,
                "method_type": "shipping",
                "destination": {k: v for k, v in place.items() if k != "id"},
                "description": option["title"],
            }
        ]

    def _ship(self, order_id: str) -> Task:
        """Here the warehouse waits to be told (see the test route), so an order stays as placed."""
        yield from self._tell_agent(self.orders[order_id], "placed")

    def _tell_agent(self, order: dict, event: str) -> Task:
        if order["agent"].startswith("http"):
            yield from super()._tell_agent(order, event)


class FrontHost(Host):
    """Serves a Storefront to unsigned test platforms on this machine, and nobody else."""

    def __init__(self, products: list[Product], port: int, hub: str, secret: str, bugs: frozenset[str] = frozenset()) -> None:
        self.products, self.secret, self.bugs = products, secret, bugs
        self.base = f"http://127.0.0.1:{port}"
        self.platforms: dict[str, dict] = {}
        self.events: dict[str, str] = {}
        super().__init__("shop", hub, 1.0)

    def reset(self, options: dict) -> None:
        super().reset(options)
        self.clock = Clock(1.0, int(time.time()))
        self.party = Storefront(self.party.key, self.party.jwks, self.bugs, products=self.products)
        self.party.base_url = self.base
        self.party.clock_ms = self.clock.ms

    def serve(self, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
        if path.startswith("/_test/"):
            return self.control(path, headers, body)
        if path == "/.well-known/ucp":
            return self._json(200, discovery_profile(self.base))
        shipped = re.fullmatch(r"/testing/simulate-shipping/(\w+)", path)
        if shipped:
            return self._simulate_shipping(shipped.group(1), headers)
        try:
            platform = self._platform(headers.get("ucp-agent", ""))
        except _Refused as refused:
            return self._json(refused.status, {"code": refused.code, "content": refused.content})
        try:
            data = json.loads(body) if body else {}
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"code": "invalid_json", "content": "The body must be a JSON object."})
        capabilities = platform["ucp"].get("capabilities", {})
        ap2 = any(e.get("version") == UCP_VERSION for e in capabilities.get(AP2_CAPABILITY, ()))
        orders = capabilities.get(ORDER_CAPABILITY) or [{}]
        webhook = (orders[0].get("config") or {}).get("webhook_url", "")
        extra = {"webhook-url": webhook if urlsplit(webhook).hostname in LOCAL else ""}
        request = Request("platform", method, path, data, headers.get("idempotency-key"), ap2, extra)
        reply = self.drive(self.party.handle(request), "front")
        return self._json(reply.status, reply.body)

    def _json(self, status: int, body: Any) -> tuple[int, dict, bytes]:
        wire = {"status": status, "headers": {}, "body": dumps(body)}
        sign_message(wire, self.party.key, self.party.now())
        return status, wire["headers"], wire["body"]

    def _platform(self, agent: str) -> dict:
        """Read the caller's profile. Only this machine is contacted, whatever the header says."""
        found = re.search(r'profile="([^"]+)"', agent)
        if not found or urlsplit(found.group(1)).hostname not in LOCAL:
            raise _Refused(400, "invalid_profile_url", "UCP-Agent must name a profile on this machine.")
        url = found.group(1)
        if url not in self.platforms:
            answer = send(url, "GET", b"", {}, 5)
            if answer is None or answer[0] != 200:
                raise _Refused(424, "profile_unreachable", f"Could not read {url}")
            self.platforms[url] = json.loads(answer[2])
        version = self.platforms[url]["ucp"].get("version")
        if version != UCP_VERSION:
            raise _Refused(422, "version_unsupported", f"This shop speaks UCP {UCP_VERSION}, not {version}.")
        return self.platforms[url]

    def _simulate_shipping(self, order_id: str, headers: dict) -> tuple[int, dict, bytes]:
        if headers.get("simulation-secret") != self.secret:
            return self._json(403, {"code": "forbidden", "content": "Wrong or missing Simulation-Secret."})
        order = self.party.orders.get(order_id)
        if order is None:
            return self._json(404, {"code": "not_found", "content": "No such order."})
        if not order["shipped"]:
            self.spawn(self.party._dispatch(order), "front")
        return self._json(200, {"status": "shipping"})

    def call(self, call: Call, trace: str) -> Reply | None:
        if not call.dst.startswith("http"):
            return super().call(call, trace)
        occurred = self.events.setdefault(call.idem, str(self.party.now()))  # a retry keeps both headers
        url = urlsplit(call.dst)
        headers = {
            "ucp-agent": f'profile="{self.base}/.well-known/ucp"',
            "webhook-id": call.idem,
            "webhook-timestamp": occurred,
        }
        wire = {"method": "POST", "authority": url.netloc, "path": url.path, "headers": headers, "body": dumps(call.body)}
        sign_message(wire, self.party.key, self.party.now())
        answer = send(call.dst, "POST", wire["body"], headers, call.timeout_ms / 1000)
        return Reply(answer[0], {}) if answer else None


class _Refused(Exception):
    def __init__(self, status: int, code: str, content: str) -> None:
        super().__init__(content)
        self.status, self.code, self.content = status, code, content


def read_products(folder: Path) -> list[Product]:
    """The suite's own sample shop: products.csv and inventory.csv."""
    with (folder / "inventory.csv").open(encoding="utf-8") as file:
        stock = {r["product_id"]: int(r["quantity"]) for r in csv.DictReader(file)}
    with (folder / "products.csv").open(encoding="utf-8") as file:
        return [Product(r["id"], r["title"], int(r["price"]), stock.get(r["id"], 0), r["title"]) for r in csv.DictReader(file)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--hub", required=True)
    parser.add_argument("--data", type=Path, required=True, help="folder with products.csv and inventory.csv")
    parser.add_argument("--secret", required=True, help="value the suite sends as Simulation-Secret")
    parser.add_argument("--bug", action="append", default=[], help="switch on a planted bug")
    args = parser.parse_args()
    listen(FrontHost(read_products(args.data), args.port, args.hub, args.secret, frozenset(args.bug)), args.port)
    threading.Event().wait()


if __name__ == "__main__":
    main()

__all__ = ["FrontHost", "Storefront", "discovery_profile"]
