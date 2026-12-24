"""The five money rules, checked after every run against what really happened.

This module sees the provider's ledger and the shop's orders. It is the referee of the
simulator, not the judge of a dispute: verdict.py never imports it.
"""

from __future__ import annotations

from dataclasses import dataclass

from .crypto import SignatureError, jws_payload, jws_verify
from .mandates import Chain, MandateError, fair_price, goods_of, goods_problems, payment_problems, read_chain, signed_lines
from .runtime import LEEWAY_S

RULES = {
    "over_mandate": "The buyer is never charged more than the mandate allows.",
    "charged_twice": "The buyer is never charged twice for one request.",
    "order_without_payment": "There is no order without a payment.",
    "payment_without_order": "There is no payment without an order or a refund.",
    "unexplained_charge": "Every charge is explained by a valid signed record.",
}


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str


def check(ledger: list[dict], orders: list[dict], jwks: dict[str, dict]) -> list[Violation]:
    """Return every violation. `ledger` and `orders` are the final state of a run."""
    found: list[Violation] = []
    charges = [e for e in ledger if e["kind"] == "charge"]
    refunds: dict[str, int] = {}
    for entry in ledger:
        if entry["kind"] == "refund":
            refunds[entry["charge_id"]] = refunds.get(entry["charge_id"], 0) + entry["amount"]

    chains: dict[str, Chain] = {}
    per_intent: dict[str, list[str]] = {}
    for charge in charges:
        try:
            chain = read_chain(charge["mandate"], jwks["user"])
        except MandateError as error:
            found.append(Violation("unexplained_charge", f"{charge['charge_id']}: {error.code}"))
            continue
        chains[charge["charge_id"]] = chain
        per_intent.setdefault(chain.open_ref, []).append(charge["charge_id"])
        found += _amount(charge, chain) + _record(charge, chain, jwks)

    for ids in per_intent.values():
        if len(ids) > 1:
            found.append(Violation("charged_twice", f"{len(ids)} charges for one request: {', '.join(ids)}"))

    unclaimed = {i: c for i, c in chains.items()}
    by_id = {c["charge_id"]: c for c in charges}
    for order in orders:
        match = next((i for i, c in unclaimed.items() if c.closed["transaction_id"] == order["transaction_id"]), None)
        total = next(t["amount"] for t in order["totals"] if t["type"] == "total")
        if match is None or by_id[match]["amount"] < total:
            found.append(Violation("order_without_payment", f"{order['id']} has no payment of {total}"))
        if match is None:
            continue
        del unclaimed[match]
        signed = jws_payload(read_chain(order["checkout_mandate"], jwks["user"]).closed["checkout_jwt"])
        found += _goods(order, signed, jwks) + _delivery(order, signed, by_id[match]["amount"] - refunds.get(match, 0))
    for charge_id in unclaimed:
        kept = by_id[charge_id]["amount"] - refunds.get(charge_id, 0)
        if kept > 0:
            found.append(Violation("payment_without_order", f"{charge_id} keeps {kept} and has no order"))
    return found


def _amount(charge: dict, chain: Chain) -> list[Violation]:
    closed = chain.closed["payment_amount"]
    if charge["amount"] > closed["amount"] or charge["currency"] != closed["currency"] or payment_problems(chain):
        return [Violation("over_mandate", f"{charge['charge_id']} took {charge['amount']}, mandate says {closed['amount']}")]
    return []


def _record(charge: dict, chain: Chain, jwks: dict) -> list[Violation]:
    if charge["at"] > chain.open["exp"] + LEEWAY_S:
        return [Violation("unexplained_charge", f"{charge['charge_id']} used an expired mandate")]
    try:
        _, receipt = jws_verify(charge["receipt"], jwks["psp"])
    except SignatureError as error:
        return [Violation("unexplained_charge", f"{charge['charge_id']}: receipt {error}")]
    if (receipt["reference"], receipt["amount"]) != (chain.closed_ref, charge["amount"]):
        return [Violation("unexplained_charge", f"{charge['charge_id']}: the receipt is for something else")]
    return []


def _goods(order: dict, signed: dict, jwks: dict) -> list[Violation]:
    """The buyer's request must cover the signed goods, and the order must be for exactly those."""
    problems = goods_problems(read_chain(order["checkout_mandate"], jwks["user"]), goods_of(signed))
    if [(x["sku"], x["quantity"], x["charged"]) for x in order["lines"]] != signed_lines(signed):
        problems.append("the order is not what was signed")
    return [Violation("unexplained_charge", f"{order['id']}: {problems[0]}")] if problems else []


def _delivery(order: dict, signed: dict, kept: int) -> list[Violation]:
    """The shop keeps the signed price of what it sent, give or take less than one minor unit a line."""
    sent = {s["sku"]: s["quantity"] for s in order["shipped"]}
    fair = fair_price(signed, sent)
    if kept > fair:
        return [Violation("payment_without_order", f"{order['id']} keeps {kept} for goods worth {fair}")]
    return []


def check_world(world) -> list[Violation]:  # noqa: ANN001 - a sim.World
    if not world.quiet:
        return [Violation("payment_without_order", "the system never came to rest")]
    return check(world.psp.ledger, list(world.shop.orders.values()), world.psp.jwks)
