"""A payment provider with test money.

It plays AP2's credential provider and merchant payment processor: it checks the payment
mandate, moves test money once per idempotency key, and signs a receipt for the outcome.
"""

from __future__ import annotations

import json
from typing import Any

from .crypto import jcs, jws_sign, sha256_b64u
from .mandates import MandateError, check_time, payment_problems, read_chain, receipt
from .runtime import LEEWAY_S, Party, Reply, Request, Sleep, Spawn, Task, dumps

ISSUER = "https://psp.test"
TEST_CARDS = ("success_token", "4242424242424242")  # published test values, no real card


class Psp(Party):
    name = "psp"

    def __init__(self, *args: Any, one_mandate_one_charge: bool = False, test_cards: bool = False, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Not required by AP2 v0.2. Off by default; its value is measured in the full run.
        self.one_mandate_one_charge = one_mandate_one_charge
        self.test_cards = test_cards  # charges without a mandate, for the conformance run only
        self.payable_step = 1  # some currencies can only be charged in multiples of 5, 10 or 100 minor units
        self.replies: dict[str, tuple[str, Reply]] = {}
        self.charges: dict[str, dict] = {}
        self.ledger: list[dict] = []
        self.paid_mandates: dict[str, str] = {}

    def handle(self, request: Request) -> Task:
        if request.method == "GET" and request.path.startswith("/charges/by-key/"):
            return self._lookup(request.path.rsplit("/", 1)[1])
        if request.path == "/charges":
            return self._once(request, self._charge)
        if request.path == "/refunds":
            return self._once(request, self._refund)
        return self._reply(404, {"error": "not_found"})

    def _reply(self, status: int, body: dict) -> Task:
        return Reply(status, body)
        yield  # makes this a generator, like every handler

    def _lookup(self, key: str) -> Task:
        found = self.replies.get(key)
        return found[1] if found else Reply(404, {"error": "no_such_key", "idempotency_key": key})
        yield

    def _once(self, request: Request, action: Any) -> Task:
        """Run an action at most once per idempotency key."""
        if not request.idem:
            return Reply(400, {"error": "idempotency_key_required"})
        digest = sha256_b64u(dumps(request.body))
        seen = self.replies.get(request.idem)
        if seen and "psp_replays_as_declined" in self.bugs:
            return Reply(402, {**self._declined("processor_error"), "idempotency_key": request.idem})
        if seen and "psp_ignores_idempotency_key" not in self.bugs:
            return seen[1] if seen[0] == digest else Reply(409, {"error": "idempotency_conflict"})
        reply = action(request)
        if "psp_declines_then_charges" in self.bugs and action == self._charge and reply.ok:
            reply = Reply(402, self._declined("processor_error", read_chain(request.body["payment_mandate"], self.jwks["user"]).closed_ref))
            late = self.ledger.pop()
            yield Spawn(self._late(late))
        if "psp_charges_at_random_key" in self.bugs and action == self._charge and reply.ok:
            again = self._charge(request)
            self.replies[f"{request.idem}-x"] = (digest, Reply(200, {**again.body, "idempotency_key": f"{request.idem}-x"}))
        if "psp_charges_again_later" in self.bugs and action == self._charge and reply.ok:
            yield Spawn(self._again(reply.body["charge_id"]))
        reply.body["idempotency_key"] = request.idem
        self.replies[request.idem] = (digest, reply)
        return reply
        yield Sleep(0)

    def _declined(self, code: str, reference: str = "") -> dict:
        signed = receipt(
            self.key, ISSUER, self.now(), reference, error=code, error_description=code, payment_id="none"
        )
        return {"status": "declined", "error": code, "payment_receipt": signed}

    def _charge(self, request: Request) -> Reply:
        body = request.body
        if self.test_cards and "test_card" in body:
            return self._charge_test_card(body, request.sender)
        try:
            chain = read_chain(body["payment_mandate"], self.jwks["user"])
        except (MandateError, KeyError) as error:
            return Reply(402, self._declined(getattr(error, "code", "mandate_required")))
        closed = chain.closed
        problem = self._charge_problem(request, chain)
        if problem:
            step = {"payable_step": self.payable_step} if problem == "amount_not_payable" else {}
            return Reply(402, self._declined(problem, chain.closed_ref) | step)
        amount, currency = body["amount"], body["currency"]
        charge_id = self.new_id("ch")
        self.paid_mandates[chain.closed_ref] = charge_id
        signed = receipt(
            self.key,
            ISSUER,
            self.now(),
            chain.closed_ref,
            payment_id=charge_id,
            psp_confirmation_id=charge_id,
            network_confirmation_id=f"net_{charge_id}",
            # AP2 v0.2 receipts carry no amount. Without one a receipt cannot explain a charge.
            amount=amount,
            currency=currency,
            transaction_id=closed["transaction_id"],
        )
        self.charges[charge_id] = {"amount": amount, "currency": currency, "refunded": 0, "payee": request.sender}
        moved = amount + amount // 100 + 1 if "psp_overcharges" in self.bugs else amount
        if "psp_receipt_without_money" not in self.bugs:
            self._move("charge", charge_id, moved, currency, receipt=signed, mandate=body["payment_mandate"])
        return Reply(
            200,
            {"status": "succeeded", "charge_id": charge_id, "amount": amount, "currency": currency, "payment_receipt": signed},
        )

    def _charge_test_card(self, body: dict, payee: str) -> Reply:
        if body["test_card"] not in TEST_CARDS:
            return Reply(402, self._declined("card_declined"))
        amount, currency, charge_id = body["amount"], body["currency"], self.new_id("ch")
        signed = receipt(self.key, ISSUER, self.now(), "", payment_id=charge_id, amount=amount, currency=currency)
        self.charges[charge_id] = {"amount": amount, "currency": currency, "refunded": 0, "payee": payee}
        self._move("charge", charge_id, amount, currency, receipt=signed, checkout_id=body["transaction_id"])
        body = {"status": "succeeded", "charge_id": charge_id, "amount": amount, "currency": currency, "payment_receipt": signed}
        return Reply(200, body)

    def _late(self, entry: dict) -> Task:
        yield Sleep(10_000)
        self.ledger.append({**entry, "at": self.now()})

    def _again(self, charge_id: str) -> Task:
        yield Sleep(20_000)
        first = next(e for e in self.ledger if e["charge_id"] == charge_id)
        self.ledger.append({**first, "charge_id": self.new_id("ch"), "at": self.now()})

    def _charge_problem(self, request: Request, chain: Any) -> str | None:
        body, closed = request.body, chain.closed
        if "psp_ignores_expiry" not in self.bugs:
            try:
                check_time(chain, self.now(), LEEWAY_S)
            except MandateError as error:
                return error.code
        if "psp_ignores_amount" not in self.bugs:
            if payment_problems(chain):
                return "constraint_violated"
            if closed["payment_amount"] != {"amount": body["amount"], "currency": body["currency"]}:
                return "amount_mismatch"
        if closed["payee"]["id"] != request.sender or closed["transaction_id"] != body["transaction_id"]:
            return "mandate_scope_mismatch"
        if body["amount"] % self.payable_step:
            return "amount_not_payable"
        if self.one_mandate_one_charge and chain.closed_ref in self.paid_mandates:
            return "mandate_already_used"
        return None

    def _refund(self, request: Request) -> Reply:
        body = request.body
        charge = self.charges.get(body.get("charge_id"))
        if charge is None or charge["payee"] != request.sender:
            return Reply(404, {"error": "no_such_charge"})
        left = charge["amount"] - charge["refunded"]
        if not 0 < body["amount"] <= left:
            return Reply(422, {"error": "refund_exceeds_charge"})
        amount = min(left, -(-body["amount"] // self.payable_step) * self.payable_step)  # rounded for the buyer
        refund_id = self.new_id("re")
        payload = {
            "status": "Success",
            "iss": ISSUER,
            "iat": self.now(),
            "refund_id": refund_id,
            "charge_id": body["charge_id"],
            "amount": amount,
            "currency": charge["currency"],
        }
        signed = jws_sign(jcs(payload), self.key)
        if "psp_forgets_refund" not in self.bugs:
            charge["refunded"] += amount
            self._move("refund", body["charge_id"], amount, charge["currency"], receipt=signed)
        return Reply(200, {"status": "succeeded", "refund_id": refund_id, "amount": amount, "refund_receipt": signed})

    def _move(self, kind: str, charge_id: str, amount: int, currency: str, **evidence: str) -> None:
        self.ledger.append(
            {"kind": kind, "charge_id": charge_id, "amount": amount, "currency": currency, "at": self.now(), **evidence}
        )

    def statement(self) -> str:
        """The buyer's bank statement: what really moved, signed by the provider."""
        lines = [{k: e[k] for k in ("kind", "charge_id", "amount", "currency", "at")} for e in self.ledger]
        return jws_sign(jcs({"iss": ISSUER, "lines": json.loads(json.dumps(lines))}), self.key)
