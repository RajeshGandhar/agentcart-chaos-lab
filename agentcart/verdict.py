"""Decide which party broke which rule, from signed records only.

Input: the JSON evidence file. Nothing else. The judge has no access to the simulator, the
fault schedule or the ledger objects; tests/test_verdict.py checks the imports.

Principles, in the order they are applied:
  1. A record counts only if its signature verifies. A changed record is ignored.
  2. A record signed by X and held by Y proves that Y received it. X's own copy proves only
     that X wrote it.
  3. The bank statement says what money moved. Whoever moved or kept money has to show a
     signed reason for it. If they cannot, the fault is theirs, unless the records that remain
     show that the reason was signed and is only missing here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field

from .crypto import SignatureError, jws_payload, jws_verify, sha256_b64u, verify_message
from .mandates import (
    Chain,
    MandateError,
    checkout_jwt,
    fair_price,
    goods_of,
    goods_problems,
    payment_problems,
    read_chain,
    signed_lines,
    total_of,
)

LEEWAY_S = 30


@dataclass(frozen=True)
class Breach:
    party: str
    rule: str
    reason: str
    records: tuple[str, ...] = ()


@dataclass
class Record:
    ref: str
    signer: str
    holders: set[str]
    created: int
    message: dict
    body: dict
    received: bool = False  # someone other than the signer holds it


@dataclass
class Verdict:
    breaches: list[Breach]
    ignored: int  # records whose signature did not verify
    records: list[Record] = field(default_factory=list)

    @property
    def parties(self) -> set[str]:
        return {b.party for b in self.breaches}


class _Case:
    """The verified records, indexed the way the questions need them."""

    def __init__(self, evidence: dict) -> None:
        self.keys = evidence["keys"]
        self.records: dict[str, Record] = {}
        self.ignored = 0
        for item in evidence["records"]:
            self._add(item)
        _, statement = jws_verify(evidence["statement"], self.keys["psp"])
        self.charges = {x["charge_id"]: x for x in statement["lines"] if x["kind"] == "charge"}
        self.refunded: dict[str, int] = defaultdict(int)
        for line in statement["lines"]:
            if line["kind"] == "refund":
                self.refunded[line["charge_id"]] += line["amount"]
        self._index()

    def _add(self, item: dict) -> None:
        message = {**item["message"], "body": item["message"]["body"].encode()}
        try:
            signer, created = verify_message(message, self.keys)
        except SignatureError:
            self.ignored += 1
            return
        ref = sha256_b64u(message["headers"]["signature"])[:10]
        body = json.loads(message["body"]) if message["body"] else {}
        record = self.records.setdefault(ref, Record(ref, signer, set(), created, message, body))
        record.holders.add(item["holder"])
        record.received |= item["holder"] != signer

    def _index(self) -> None:
        self.asks: list[Record] = []  # shop -> provider: charge requests
        self.refund_asks: list[Record] = []
        self.answers: dict[str, list[Record]] = defaultdict(list)  # idempotency key -> provider's replies
        self.receipts: dict[str, tuple[Record, dict]] = {}  # charge id -> provider's success receipt
        self.declines: dict[str, list[Record]] = defaultdict(list)  # closed mandate -> provider's refusals
        self.payment_chains: dict[str, Chain] = {}  # closed mandate -> chain
        self.checkout_chains: dict[str, tuple[Record, Chain]] = {}  # checkout hash -> chain
        self.shop_receipts: list[tuple[Record, dict]] = []  # checkout receipts, with the reply that carried them
        self.checkout_of: dict[str, str] = {}  # checkout hash (AP2 transaction_id) -> checkout id
        self.checkouts: dict[str, list[Record]] = defaultdict(list)  # checkout id -> shop's signed views
        self.orders: dict[str, list[Record]] = defaultdict(list)  # checkout id -> shop's signed order states
        for record in self.records.values():
            path, body = record.message.get("path", ""), record.body
            if record.signer == "shop" and path == "/charges":
                self.asks.append(record)
                self._chain(body.get("payment_mandate"))
            elif record.signer == "shop" and path == "/refunds":
                self.refund_asks.append(record)
            elif record.signer == "shop" and path == "/webhooks/orders":
                self.orders[body["checkout_id"]].append(record)
            elif record.signer == "agent" and path.endswith("/complete"):
                self._complete_request(record)
            elif record.signer == "psp" and "status" in record.message:
                self._provider_reply(record)
            elif record.signer == "shop" and "line_items" in body and "status" in body:
                self.checkouts[body["id"]].append(record)
                if "merchant_authorization" in body.get("ap2", {}):
                    self.checkout_of[sha256_b64u(checkout_jwt(body))] = body["id"]
                self._shop_receipt(record)

    def _chain(self, token: str | None) -> Chain | None:
        try:
            chain = read_chain(token or "", self.keys["user"])
        except MandateError:
            return None
        self.payment_chains[chain.closed_ref] = chain
        return chain

    def _complete_request(self, record: Record) -> None:
        body = record.body
        self._chain(body["payment"]["instruments"][0]["credential"]["token"])
        try:
            chain = read_chain(body["ap2"]["checkout_mandate"], self.keys["user"])
        except MandateError:
            return
        self.checkout_chains[chain.closed["checkout_hash"]] = (record, chain)
        self.checkout_of[chain.closed["checkout_hash"]] = jws_payload(chain.closed["checkout_jwt"])["id"]

    def _provider_reply(self, record: Record) -> None:
        body = record.body
        self.answers[body.get("idempotency_key", "")].append(record)
        if "payment_receipt" not in body:
            return
        receipt = self._read(body["payment_receipt"], "psp")
        if receipt and receipt["status"] == "Success":
            self.receipts[receipt["payment_id"]] = (record, receipt)

    def _shop_receipt(self, record: Record) -> None:
        extra = record.body.get("ap2", {})
        receipt = self._read(extra.get("checkout_receipt"), "shop")
        if receipt:
            self.shop_receipts.append((record, receipt))
        paid = self._read(extra.get("payment_receipt"), "psp")
        if paid and paid["status"] == "Success":
            self.receipts.setdefault(paid["payment_id"], (record, paid))

    def _read(self, token: str | None, signer: str) -> dict | None:
        try:
            return jws_verify(token or "", self.keys[signer])[1]
        except SignatureError:
            return None

    # --- questions ------------------------------------------------------------------------

    def chain_of_charge(self, charge_id: str) -> Chain | None:
        found = self.receipts.get(charge_id)
        return self.payment_chains.get(found[1]["reference"]) if found else None

    def answer_for(self, charge_id: str) -> Record | None:
        """The provider's own reply that announced this charge. It names the request's key."""
        found = [r for replies in self.answers.values() for r in replies if r.body.get("charge_id") == charge_id]
        return max(found, key=lambda r: r.received, default=None)

    def asks_for(self, closed_ref: str) -> list[Record]:
        out = []
        for ask in self.asks:
            chain = self._chain(ask.body.get("payment_mandate"))
            if chain and chain.closed_ref == closed_ref:
                out.append(ask)
        return out

    def false_declines(self, closed_ref: str) -> list[Record]:
        """Provider replies that deny a charge the statement shows."""
        keys = {a.message["headers"].get("idempotency-key") for a in self.asks_for(closed_ref)}
        return [r for k in keys for r in self.answers.get(k, []) if r.body.get("status") == "declined"]

    def rejections(self, chain: Chain) -> list[Record]:
        """The shop's signed error receipts for the checkout mandate that goes with this payment."""
        signed = self.checkout_chains.get(chain.closed["transaction_id"])
        if not signed:
            return []
        return [r for r, x in self.shop_receipts if x["status"] == "Error" and x["reference"] == signed[1].closed_ref]

    def confirmed(self) -> dict[str, Record]:
        """Checkout id -> a record in which the shop confirms an order for it."""
        out = {r.body["id"]: r for r, x in self.shop_receipts if x["status"] == "Success"}
        return {**{checkout: states[0] for checkout, states in self.orders.items()}, **out}


def judge(evidence: dict) -> Verdict:
    case = _Case(evidence)
    breaches: list[Breach] = []
    by_open: dict[str, list[tuple[str, Chain]]] = defaultdict(list)
    for charge_id in case.charges:
        chain = case.chain_of_charge(charge_id) or _guess_chain(case, charge_id)
        if chain is None:
            breaches.append(Breach("psp", "unexplained_charge", f"The provider shows no signed mandate for {charge_id}."))
            continue
        by_open[chain.open_ref].append((charge_id, chain))
        breaches += _check_amount(case, charge_id, chain) + _check_expiry(case, charge_id, chain)
    for charges in by_open.values():
        if len(charges) > 1:
            breaches += _charged_twice(case, charges)
        breaches += _outcome(case, charges)
    breaches += _unpaid_orders(case)
    unique = list(dict.fromkeys(breaches))
    return Verdict(unique, case.ignored, sorted(case.records.values(), key=lambda r: r.created))


def _guess_chain(case: _Case, charge_id: str) -> Chain | None:
    """No receipt survives for this charge: fall back to a signed request for the same money."""
    charge, known = case.charges[charge_id], {r[1]["reference"] for r in case.receipts.values()}
    options = {}
    for ask in case.asks:
        chain = case._chain(ask.body.get("payment_mandate"))
        if chain and ask.body["amount"] == charge["amount"] and ask.received:
            options[chain.closed_ref] = chain
    fresh = [c for ref, c in options.items() if ref not in known]
    if len(fresh) == 1:
        return fresh[0]
    return next(iter(options.values())) if len(options) == 1 else None


def _check_amount(case: _Case, charge_id: str, chain: Chain) -> list[Breach]:
    charge, closed = case.charges[charge_id], chain.closed["payment_amount"]
    if charge["amount"] <= closed["amount"] and charge["currency"] == closed["currency"] and not payment_problems(chain):
        return []
    out = [Breach("psp", "over_mandate", f"Took {charge['amount']} on a mandate for {closed['amount']}.", _refs(case, charge_id))]
    greedy = [a for a in case.asks_for(chain.closed_ref) if a.body["amount"] > closed["amount"]]
    if greedy:
        out.append(Breach("shop", "over_mandate", f"Asked for {greedy[0].body['amount']}, more than was signed.", (greedy[0].ref,)))
    return out


def _check_expiry(case: _Case, charge_id: str, chain: Chain) -> list[Breach]:
    limit = chain.open["exp"] + LEEWAY_S
    if case.charges[charge_id]["at"] <= limit:
        return []
    out = [Breach("psp", "unexplained_charge", "Charged on a mandate that had expired by its own clock.", _refs(case, charge_id))]
    accepted = case.checkout_chains.get(chain.closed["transaction_id"])
    first = min((a.created for a in case.asks_for(chain.closed_ref)), default=0)
    if accepted and first > limit:
        out.append(Breach("shop", "unexplained_charge", "Accepted a mandate that had expired by its own clock."))
    return out


def _refs(case: _Case, charge_id: str) -> tuple[str, ...]:
    found = case.receipts.get(charge_id)
    return (found[0].ref,) if found else ()


def _charged_twice(case: _Case, charges: list[tuple[str, Chain]]) -> list[Breach]:
    out: list[Breach] = []
    by_closed: dict[str, list[str]] = defaultdict(list)
    for charge_id, chain in charges:
        by_closed[chain.closed_ref].append(charge_id)
    for closed_ref, ids in by_closed.items():
        if len(ids) > 1:
            out += _same_mandate_twice(case, closed_ref, ids)
    if len(by_closed) > 1:
        out += _two_mandates(case, {chain.closed_ref: chain for _, chain in charges})
    return out


def _same_mandate_twice(case: _Case, closed_ref: str, ids: list[str]) -> list[Breach]:
    asked = {a.message["headers"].get("idempotency-key"): a for a in case.asks_for(closed_ref)}
    if len(asked) >= len(ids):
        refs = tuple(a.ref for a in asked.values())
        return [Breach("shop", "charged_twice", f"Sent {len(asked)} charge requests with different keys for one mandate.", refs)]
    # Fewer requests than charges. The provider's replies tell whether requests are missing from the file.
    replies = [r for r in (case.answer_for(i) for i in ids) if r]
    if len({r.body.get("idempotency_key") for r in replies}) == len(ids):
        if all(r.received for r in replies):
            refs = tuple(r.ref for r in replies)
            return [Breach("shop", "charged_twice", f"Holds the provider's answers to {len(ids)} requests with different keys.", refs)]
        return []  # the provider's own copy of a reply proves neither side's story
    refs = tuple(r for i in ids for r in _refs(case, i))
    return [Breach("psp", "charged_twice", f"Charged {len(ids)} times on {len(asked)} request key(s).", refs)]


def _two_mandates(case: _Case, chains: dict[str, Chain]) -> list[Breach]:
    """Two signed purchases for one request. Fine for the agent only after a signed rejection."""
    rejected = {ref: case.rejections(chain) for ref, chain in chains.items()}
    if sum(1 for records in rejected.values() if not records) > 1:
        return [Breach("agent", "charged_twice", "Signed a second purchase without a signed rejection of the first.")]
    return [_false_rejection(case, ref, records[0], "charged_twice") for ref, records in rejected.items() if records]


def _false_rejection(case: _Case, closed_ref: str, record: Record, rule: str) -> Breach:
    lies = case.false_declines(closed_ref)
    if lies:
        return Breach("psp", rule, "Signed a refusal for a charge that its statement shows.", (lies[0].ref,))
    return Breach("shop", rule, "Told the agent the payment failed without a signed refusal from the provider.", (record.ref,))


def _outcome(case: _Case, charges: list[tuple[str, Chain]]) -> list[Breach]:
    """Every charge needs an order for its full value, or its money back."""
    out: list[Breach] = []
    confirmed, served = case.confirmed(), set()
    # Of two charges for one order, the shop settles the one it knows: the one it asked to refund.
    known = {a.body["charge_id"] for a in case.refund_asks}
    for charge_id, chain in sorted(charges, key=lambda c: c[0] not in known):
        # Money taken beyond the mandate is the provider's breach (see _check_amount) unless the
        # shop asked for it, so the shop answers only for what it asked for.
        asked = max((a.body["amount"] for a in case.asks_for(chain.closed_ref)), default=None)
        taken = case.charges[charge_id]["amount"]
        kept = min(taken, asked or taken) - case.refunded[charge_id]
        checkout_id = case.checkout_of.get(chain.closed["transaction_id"])
        if checkout_id in confirmed and checkout_id not in served:
            served.add(checkout_id)
            signed, states = case.checkout_chains.get(chain.closed["transaction_id"]), case.orders.get(checkout_id, [])
            out += _goods(signed) + _changed_order(signed, states)
            out += _short_delivery(case, charge_id, kept, states, signed)
        elif kept > 0 and checkout_id not in served:
            lies = case.false_declines(chain.closed_ref)
            asks = tuple(a.ref for a in case.asks_for(chain.closed_ref)[:1])
            if lies:
                reason = "Signed a refusal for a charge that its statement shows."
                out.append(Breach("psp", "payment_without_order", reason, (lies[0].ref,)))
            else:
                reason = "Asked for this payment and shows neither an order nor a refund."
                out.append(Breach("shop", "payment_without_order", reason, asks))
    return out


def _goods(signed: tuple[Record, Chain] | None) -> list[Breach]:
    if not signed:
        return []
    record, chain = signed
    problems = goods_problems(chain, goods_of(jws_payload(chain.closed["checkout_jwt"])))
    if not problems:
        return []
    return [
        Breach("agent", "unexplained_charge", f"Signed for goods the buyer had not asked for: {problems[0]}.", (record.ref,)),
        Breach("shop", "unexplained_charge", "Accepted a mandate whose goods break the buyer's own limits.", (record.ref,)),
    ]


def _changed_order(signed: tuple[Record, Chain] | None, states: list[Record]) -> list[Breach]:
    """The order the shop reports must be the checkout the buyer signed."""
    if not signed:
        return []
    agreed = signed_lines(jws_payload(signed[1].closed["checkout_jwt"]))
    for state in states:
        reported = [(x["item"]["id"], x["quantity"]["original"], total_of(x)) for x in state.body["line_items"]]
        if reported != agreed:
            reason = "Changed the order after the buyer had signed for other terms."
            return [Breach("shop", "unexplained_charge", reason, (signed[0].ref, state.ref))]
    return []


def _short_delivery(
    case: _Case, charge_id: str, kept: int, states: list[Record], signed: tuple[Record, Chain] | None
) -> list[Breach]:
    shipped = [r for r in states if r.body["fulfillment"]["events"]]
    if not shipped:
        return []
    state = shipped[-1]
    if signed:
        sent = {x["item"]["id"]: x["quantity"]["fulfilled"] for x in state.body["line_items"]}
        fair = fair_price(jws_payload(signed[1].closed["checkout_jwt"]), sent)
    else:  # the signed checkout is missing: the shop's own report is the best record left
        lines = [(total_of(x), x["quantity"]) for x in state.body["line_items"]]
        fair = sum(-(-paid * units["fulfilled"] // units["total"]) for paid, units in lines)
    if kept <= fair:
        return []
    due = kept + case.refunded[charge_id] - fair
    asked = [a for a in case.refund_asks if a.body["charge_id"] == charge_id]
    done = [r for a in asked for r in case.answers.get(a.message["headers"]["idempotency-key"], []) if r.body.get("status") == "succeeded"]
    # A request counts against the provider only if the provider had it. The shop must keep asking.
    if any(a.body["amount"] >= due and (a.received or done) for a in asked):
        reason = "Confirmed a refund that its statement does not show."
        return [Breach("psp", "payment_without_order", reason, ((done or asked)[0].ref,))]
    what = f"asked for {asked[0].body['amount']} without an answer or in too small an amount" if asked else "asked for no refund"
    return [Breach("shop", "payment_without_order", f"Owes the buyer {due} for goods not sent and {what}.", (state.ref,))]


def _unpaid_orders(case: _Case) -> list[Breach]:
    paid = set()
    for charge_id in case.charges:
        chain = case.chain_of_charge(charge_id) or _guess_chain(case, charge_id)
        if chain:
            paid.add(case.checkout_of.get(chain.closed["transaction_id"]))
    receipted = {case.checkout_of.get(x["transaction_id"]) for _, x in case.receipts.values()}
    out = []
    for checkout_id, record in case.confirmed().items():
        if checkout_id in paid:
            continue
        if checkout_id in receipted:
            out.append(Breach("psp", "order_without_payment", "Signed a receipt for money that never moved.", (record.ref,)))
        else:
            reason = "Confirmed an order without a provider's receipt."
            out.append(Breach("shop", "order_without_payment", reason, (record.ref,)))
    return out
