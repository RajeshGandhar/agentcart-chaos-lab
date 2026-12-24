"""Deterministic simulator: all parties in one process, on virtual time, over a faulty network."""

from __future__ import annotations

import hashlib
import heapq
import json
from collections import Counter, deque
from collections.abc import Callable
from typing import Any

from .agent import Agent, Intent, Planner, scripted_planner
from .bugs import owner
from .crypto import make_key
from .faults import Schedule
from .pricing import DISCOUNTS, convert, price_lines
from .psp import Psp
from .runtime import Call, Party, Reply, Request, Sleep, Spawn, Task, dumps, reply_message, request_message
from .shop import Product, Shop

LATENCY_MS = 40
REORDER_LIMIT_MS = 5_000
START_S = 1_800_000_000  # an arbitrary fixed date
MAX_STEPS = 20_000
PARTY_NAMES = ("shop", "psp", "agent", "user")


def catalogue(currency: str = "USD") -> list[Product]:
    return [
        Product("rose", "Bouquet of roses", convert(3_501, currency), 50, "A dozen red roses.", ["Lovely."]),
        Product("tulip", "Spring tulips", convert(2_999, currency), 50, "Mixed tulips.", ["Fresh."]),
    ]


def build_parties(
    bugs: frozenset[str] = frozenset(), currency: str = "USD", planner: Planner = scripted_planner, *,
    deterministic: bool = True, psp_options: dict | None = None,
) -> tuple[Shop, Psp, Agent]:  # fmt: skip
    keys = {n: make_key(n, deterministic) for n in PARTY_NAMES}
    jwks = {n: k.jwk for n, k in keys.items()}

    def own(name: str) -> frozenset[str]:
        return frozenset(b for b in bugs if owner(b) == name)

    return (
        Shop(keys["shop"], jwks, own("shop"), products=catalogue(currency), currency=currency),
        Psp(keys["psp"], jwks, own("psp"), **(psp_options or {})),
        Agent(keys["agent"], jwks, own("agent"), planner=planner, deterministic=deterministic),
    )


def intents_of(schedule: Schedule) -> list[tuple[int, Intent]]:
    prices = {p.sku: p.price for p in catalogue(schedule.currency)}
    ttl = {e.at: int(e.value) for e in schedule.events if e.kind == "short_mandate"}
    out = []
    for buy in schedule.buys:
        codes = [buy.discount] if buy.discount in DISCOUNTS else []
        _, totals = price_lines([(buy.sku, buy.quantity)], [prices[buy.sku]], codes)
        limit = totals[-1]["amount"] * buy.budget_pct // 100
        out.append((buy.start_ms, Intent(buy.id, buy.sku, buy.quantity, limit, schedule.currency, ttl.get(buy.id, 900), codes)))
    return out


class World:
    """One run of one schedule."""

    def __init__(self, schedule: Schedule, bugs: frozenset[str] = frozenset(), planner: Planner = scripted_planner,
                 psp_options: dict | None = None) -> None:  # fmt: skip
        self.schedule = schedule
        self.shop, self.psp, self.agent = build_parties(bugs, schedule.currency, planner, psp_options=psp_options)
        self.parties: dict[str, Party] = {"shop": self.shop, "psp": self.psp, "agent": self.agent}
        self.time = 0
        for party in self.parties.values():
            party.clock_ms = lambda: START_S * 1000 + self.time
        self._heap: list[tuple[int, int, Callable, tuple]] = []
        self._order = 0
        self._sent: Counter[tuple[str, str, str]] = Counter()
        self._faults: dict[str, list] = {}
        self._held: dict[str, deque] = {}
        self.fired: set[int] = set()
        self.log: list[tuple[int, str, str]] = []
        self.quiet = False
        self._arm()

    # --- schedule ---------------------------------------------------------------------------

    def _arm(self) -> None:
        for index, event in enumerate(self.schedule.events):
            if event.kind == "skew":
                self.parties[event.at].skew_s += int(event.value)
                self.fired.add(index)
            elif event.kind == "short_ship":
                self.shop.short_ship[event.at] = int(event.value)
                self.fired.add(index)
            elif event.kind == "hostile":
                self.shop.hostile = str(event.value)
                self.fired.add(index)
            elif event.kind == "round":
                self.psp.payable_step = int(event.value)
                self.fired.add(index)
            elif event.kind == "short_mandate":
                self.fired.add(index)
            else:
                self._faults.setdefault(event.at, []).append((index, event))

    def _world_event(self, kind: str, value: Any, trace: str) -> None:
        purchase = self.agent.purchases.get(trace)
        product = self.shop.products[purchase.intent.sku] if purchase else None
        if kind == "price" and product:
            product.price = max(1, product.price * (100 + value) // 100)
        elif kind == "stock" and product:
            product.stock = min(product.stock, value)
        elif kind == "cancel":
            self._start(self.agent, self.agent.change_of_mind(trace), trace)

    # --- event loop -------------------------------------------------------------------------

    def at(self, delay: int, action: Callable, *args: Any) -> None:
        self._order += 1
        heapq.heappush(self._heap, (self.time + delay, self._order, action, args))

    def run(self) -> World:
        for start, intent in intents_of(self.schedule):
            self.at(start, lambda i=intent: self._start(self.agent, self.agent.buy(i), i.id))
        for _ in range(MAX_STEPS):
            if not self._heap:
                self.quiet = True
                break
            self.time, _, action, args = heapq.heappop(self._heap)
            action(*args)
        return self

    def _start(self, party: Party, task: Task, trace: str, done: Callable[[Any], None] | None = None) -> None:
        self._step(party, task, trace, done, None)

    def _step(self, party: Party, task: Task, trace: str, done: Callable | None, value: Any) -> None:
        while True:
            try:
                effect = task.send(value)
            except StopIteration as stop:
                if done:
                    done(stop.value)
                return
            if isinstance(effect, Spawn):
                self._start(party, effect.task, trace)
                value = None
                continue
            if isinstance(effect, Sleep):
                self.at(effect.ms, self._step, party, task, trace, done, None)
            else:
                self._call(party, effect, trace, lambda reply: self._step(party, task, trace, done, reply))
            return

    # --- network ----------------------------------------------------------------------------

    def _call(self, src: Party, call: Call, trace: str, resume: Callable[[Reply | None], None]) -> None:
        message = request_message(call, src.name, src.key, trace, src.now(), dumps(call.body))
        src.journal.append(("sent", message))
        waiting = [True]

        def finish(reply: Reply | None) -> None:
            if waiting[0]:
                waiting[0] = False
                resume(reply)

        def arrive() -> None:
            dst = self.parties[call.dst]
            dst.journal.append(("received", message))
            body = json.loads(message._wire["body"]) if call.body is not None else {}
            request = Request(src.name, call.method, call.path, body, call.idem)
            self._start(dst, dst.handle(request), trace, lambda reply: respond(dst, reply))

        def respond(dst: Party, reply: Reply) -> None:
            answer = reply_message(reply, message, dst.key, dst.now())
            dst.journal.append(("sent", answer))
            self._send(trace, call.op, "r", src.name, lambda: receive(answer, reply))

        def receive(answer: Any, reply: Reply) -> None:
            if waiting[0]:  # a reply after the timeout meets a closed connection
                src.journal.append(("received", answer))
                finish(Reply(reply.status, json.loads(answer._wire["body"])))

        self.at(call.timeout_ms, finish, None)
        self._send(trace, call.op, "q", call.dst, arrive)

    def _send(self, trace: str, op: str, leg: str, to: str, deliver: Callable[[], None]) -> None:
        self._sent[trace, op, leg] += 1
        label = f"{trace}:{op}:{self._sent[trace, op, leg]}:{leg}"
        delay, fate = LATENCY_MS, "delivered"
        world = []
        for index, event in self._faults.get(label, ()):
            self.fired.add(index)
            if event.kind == "lose":
                fate = "lost"
            elif event.kind == "delay":
                delay += int(event.value)
                fate = "delayed" if fate == "delivered" else fate
            elif event.kind == "repeat" and leg == "q":
                self.at(LATENCY_MS + int(event.value), self._deliver, to, deliver)
                self.log.append((self.time, label, "repeated"))
            elif event.kind == "reorder":
                fate = "held" if fate == "delivered" else fate
            else:
                world.append(event)
        self.log.append((self.time, label, fate))
        if fate == "held":
            entry = [deliver, False]
            self._held.setdefault(to, deque()).append(entry)
            self.at(REORDER_LIMIT_MS, self._release, entry)
        elif fate != "lost":
            self.at(delay, self._deliver, to, deliver)
        for event in world:
            self.log.append((self.time, label, f"{event.kind} {event.value}"))
            self._world_event(event.kind, event.value, trace)

    def _deliver(self, to: str, deliver: Callable[[], None]) -> None:
        """Deliver a message, then anything that was held back behind it."""
        deliver()
        waiting = self._held.pop(to, None)
        for entry in waiting or ():
            self.at(1, self._release, entry)

    def _release(self, entry: list) -> None:
        if not entry[1]:
            entry[1] = True
            entry[0]()

    # --- results ----------------------------------------------------------------------------

    def fingerprint(self) -> str:
        """Hash of everything that happened, down to the signatures."""
        state = {
            "log": self.log,
            "ledger": self.psp.ledger,
            "orders": self.shop.orders,
            "purchases": {k: [p.status, p.order_id] for k, p in self.agent.purchases.items()},
            "sent": [m.wire["headers"]["signature"] for p in self.parties.values() for d, m in p.journal if d == "sent"],
        }
        return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def run(schedule: Schedule, bugs: frozenset[str] | set[str] = frozenset(), **options: Any) -> World:
    return World(schedule, frozenset(bugs), **options).run()
