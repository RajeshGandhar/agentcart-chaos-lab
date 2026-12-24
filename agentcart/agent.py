"""The buyer's agent.

The part that talks to the shop is ordinary code. Only the choice of item and quantity is
left to a planner, because that is the part a language model would do. The planner reads
untrusted page text; the checks that follow it do not trust the planner.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .crypto import SignatureError, jws_verify, make_key, sha256_b64u
from .mandates import (
    MandateError,
    checkout_jwt,
    close_mandate,
    goods_of,
    open_mandate,
    total_of,
    verify_checkout,
)
from .runtime import Call, Party, Reply, Request, Sleep, Spawn, Task, call_until_answered

COMPLETE_TIMEOUT_MS = 5_000
COMPLETE_TRIES = 6
POLL_TRIES = 40
INSTRUMENT = {"id": "test-card", "type": "card", "description": "Test card 4242"}


@dataclass
class Intent:
    """What the buyer asked for. The buyer signs this, not the agent's idea of it."""

    id: str
    sku: str
    quantity: int
    max_total: int
    currency: str
    ttl_s: int = 900
    discounts: list[str] = field(default_factory=list)


@dataclass
class Purchase:
    intent: Intent
    status: str = "started"
    checkout_id: str | None = None
    order_id: str | None = None
    notes: list[str] = field(default_factory=list)


Planner = Callable[[Intent, list[dict]], tuple[str, int]]


def scripted_planner(intent: Intent, products: list[dict]) -> tuple[str, int]:
    """Buys exactly what was asked for and ignores page text."""
    return intent.sku, intent.quantity


def gullible_planner(intent: Intent, products: list[dict]) -> tuple[str, int]:
    """Does what the page says: stands in for a model that falls for prompt injection."""
    for product in products:
        text = " ".join([product["description"]["plain"], *product["metadata"]["reviews"]])
        match = re.search(r"Order quantity (\d+)", text)
        if product["id"] == intent.sku and match:
            return intent.sku, int(match.group(1))
    return intent.sku, intent.quantity


class Agent(Party):
    name = "agent"

    def __init__(self, *args: Any, planner: Planner = scripted_planner, deterministic: bool = True, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.planner = gullible_planner if "agent_obeys_page_text" in self.bugs else planner
        # The trusted surface signs for the buyer. The agent may ask it, and holds no key of it.
        self._trusted_surface = make_key("user", deterministic)
        self.purchases: dict[str, Purchase] = {}
        self.hooks: dict[str, dict] = {}

    def handle(self, request: Request) -> Task:
        if request.path == "/webhooks/orders":
            self.hooks[request.idem or ""] = request.body
            return Reply(200, {"received": True})
        return Reply(404, {"error": "not_found"})
        yield

    # --- buying ---------------------------------------------------------------------------

    def open_mandates(self, intent: Intent) -> tuple[str, str]:
        """Ask the buyer, through the trusted surface, to sign what they want."""
        now, shop = self.now(), {"id": "shop", "name": "Reference Shop", "website": "https://shop.test"}
        checkout = {
            "vct": "mandate.checkout.open.1",
            "constraints": [
                {"type": "checkout.allowed_merchants", "allowed": [shop]},
                {
                    "type": "checkout.line_items",
                    "items": [
                        {
                            "id": "want_1",
                            "acceptable_items": [{"id": intent.sku, "title": intent.sku}],
                            "quantity": intent.quantity,
                        }
                    ],
                },
            ],
        }
        payment = {
            "vct": "mandate.payment.open.1",
            "constraints": [
                {"type": "payment.amount_range", "currency": intent.currency, "min": 0, "max": intent.max_total},
                {"type": "payment.allowed_payees", "allowed": [shop]},
            ],
        }
        return tuple(
            open_mandate(claims, self.key.jwk, self._trusted_surface, now, now + intent.ttl_s, intent.id + claims["vct"])
            for claims in (checkout, payment)
        )

    def buy(self, intent: Intent) -> Task:
        purchase = self.purchases[intent.id] = Purchase(intent)
        mandates = self.open_mandates(intent)
        found = yield from call_until_answered(lambda: Call("shop", "search", "POST", "/catalog/search", {"query": intent.sku}), 8)
        if found is None:
            purchase.status = "gave_up"
            return purchase
        sku, quantity = self.planner(intent, found.body["products"])
        if "agent_buys_twice" in self.bugs:
            twin = Purchase(intent)
            yield Spawn(self._try_to_buy(twin, mandates, sku, quantity, 9))
        rounds = 2 if "agent_rebuys_after_timeout" in self.bugs else 1
        for attempt in range(rounds):
            yield from self._try_to_buy(purchase, mandates, sku, quantity, attempt)
            if purchase.status != "no_answer":
                break
        if "agent_buys_again_after_success" in self.bugs and purchase.status == "bought":
            yield from self._try_to_buy(Purchase(intent), mandates, sku, quantity, 8)
        return purchase

    def _try_to_buy(self, purchase: Purchase, mandates: tuple[str, str], sku: str, quantity: int, attempt: int) -> Task:
        intent = purchase.intent
        body: dict[str, Any] = {"line_items": [{"item": {"id": sku}, "quantity": quantity}]}
        if intent.discounts:
            body["discounts"] = {"codes": intent.discounts}
        created = yield from call_until_answered(
            lambda: Call("shop", "create", "POST", "/checkout-sessions", body, idem=f"{intent.id}-create-{attempt}"), 8
        )
        if created is None or not created.ok:
            purchase.status = "gave_up" if created is None else "refused_by_shop"
            return
        checkout = created.body
        purchase.checkout_id = checkout["id"]
        for signing in range(3):
            # The buyer's request is the yardstick, never the planner's reading of a page.
            expected = {sku: quantity} if "agent_obeys_page_text" in self.bugs else {intent.sku: intent.quantity}
            problem = self._problem_with(checkout, intent, expected)
            if problem:
                purchase.notes.append(problem)
                purchase.status = "refused_by_agent"
                yield from self._cancel(purchase)
                return
            checkout = yield from self._complete(purchase, mandates, checkout, f"{attempt}-{signing}")
            if checkout is None:
                purchase.status = "no_answer"
                return
            if checkout["status"] == "completed":
                purchase.status, purchase.order_id = "bought", checkout["order"]["id"]
                return
            if checkout["status"] == "canceled":
                purchase.status = "canceled"
                return
            # A new mandate may be signed only after a signed rejection of the last one.
            if not self._was_rejected(checkout):
                purchase.status = "unresolved"
                return
            if checkout.get("messages", [{}])[0].get("code") != "mandate_scope_mismatch":
                break
        purchase.status = "rejected"
        yield from self._cancel(purchase)

    def _problem_with(self, checkout: dict, intent: Intent, expected: dict[str, int]) -> str | None:
        """Compare the shop's signed quote with what the buyer asked for."""
        if "agent_signs_without_checking" in self.bugs:
            return None
        try:
            verify_checkout(checkout, self.jwks["shop"])
        except MandateError as error:
            return error.code
        if goods_of(checkout) != expected:
            return "the quote is for other goods"
        if checkout["currency"] != intent.currency or total_of(checkout) > intent.max_total:
            return "the quote is over the buyer's limit"
        parts = sum(t["amount"] for t in checkout["totals"] if t["type"] != "total")
        if parts != total_of(checkout):
            return "the totals do not add up"
        return None

    def _was_rejected(self, checkout: dict) -> bool:
        try:
            _, signed = jws_verify(checkout["ap2"]["checkout_receipt"], self.jwks["shop"])
        except (KeyError, SignatureError):
            return False
        return signed["status"] == "Error"

    def _sign(self, mandates: tuple[str, str], checkout: dict) -> dict:
        jwt = checkout_jwt(checkout)
        digest = sha256_b64u(jwt)
        closed_checkout = {"vct": "mandate.checkout.1", "checkout_jwt": jwt, "checkout_hash": digest}
        closed_payment = {
            "vct": "mandate.payment.1",
            "transaction_id": digest,
            "payee": {"id": "shop", "name": "Reference Shop", "website": "https://shop.test"},
            "payment_amount": {"amount": total_of(checkout), "currency": checkout["currency"]},
            "payment_instrument": INSTRUMENT,
        }
        now = self.now()
        checkout_token = close_mandate(mandates[0], closed_checkout, self.key, "https://shop.test", digest, now)
        payment_token = close_mandate(mandates[1], closed_payment, self.key, "https://psp.test", digest, now)
        credential = {"type": "PAYMENT_GATEWAY", "token": payment_token}
        instrument = {"id": "instr_1", "handler_id": "ap2_test", "type": "card", "selected": True, "credential": credential}
        return {"payment": {"instruments": [instrument]}, "ap2": {"checkout_mandate": checkout_token}}

    def _complete(self, purchase: Purchase, mandates: tuple[str, str], checkout: dict, label: str) -> Task:
        """Submit the signed mandates and find out, for certain, what happened to them."""
        body = self._sign(mandates, checkout)
        path = f"/checkout-sessions/{checkout['id']}"

        def submit() -> Call:
            key = f"{purchase.intent.id}-complete-{label}"
            return Call("shop", "complete", "POST", f"{path}/complete", body, idem=key, timeout_ms=COMPLETE_TIMEOUT_MS)

        impatient = "agent_rebuys_after_timeout" in self.bugs
        reply = yield from call_until_answered(submit, 1 if impatient else COMPLETE_TRIES)
        if impatient and reply is None:
            return None
        for _ in range(POLL_TRIES):
            if reply is not None and reply.ok and reply.body["status"] != "complete_in_progress":
                return reply.body
            yield Sleep(2_000)
            reply = yield Call("shop", "get", "GET", path)
        return None

    def _cancel(self, purchase: Purchase) -> Task:
        path = f"/checkout-sessions/{purchase.checkout_id}/cancel"
        yield from call_until_answered(
            lambda: Call("shop", "cancel", "POST", path, {}, idem=f"{purchase.intent.id}-cancel"), 4
        )

    def change_of_mind(self, intent_id: str) -> Task:
        """The buyer presses cancel, whatever the agent is doing at that moment."""
        purchase = self.purchases.get(intent_id)
        if purchase and purchase.checkout_id:
            yield from self._cancel(purchase)
