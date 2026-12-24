"""Fault schedules: plain lists of events that can be stored, replayed and shrunk.

A message is addressed by a label, `p1:charge:2:q`: purchase p1, second charge message sent
for it, request leg (`q`; the reply is `r`). Labels keep their meaning when other events are
removed, which is what makes shrinking work.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass

NETWORK = ("lose", "repeat", "delay", "reorder")
WORLD = ("price", "stock", "skew", "short_ship", "short_mandate", "cancel", "round")
OPS = ("search", "create", "complete", "get", "charge", "refund", "hook", "cancel")

# How often each message is hit. Weighted to where money moves.
_OP_WEIGHTS = {"search": 1, "create": 2, "complete": 6, "get": 2, "charge": 7, "refund": 5, "hook": 1, "cancel": 2}

SKUS = ("rose", "tulip")
CURRENCIES = ("USD", "JPY", "KWD", "INR")


@dataclass(frozen=True)
class Event:
    kind: str
    at: str = ""  # a message label, a purchase id, or empty for "from the start"
    value: int | str = 0

    @property
    def aimed(self) -> bool:
        """Whether it waits for one message. The others hold from the start of the run."""
        return ":" in self.at

    def to_json(self) -> list:
        return [self.kind, self.at, self.value]


@dataclass(frozen=True)
class Buy:
    """One purchase. It counts as an event of the story, like a fault does."""

    id: str
    sku: str = "rose"
    quantity: int = 1
    budget_pct: int = 100  # the buyer's limit, as a percentage of the current list price
    discount: str = ""
    start_ms: int = 0

    def to_json(self) -> list:
        return ["buy", self.id, self.sku, self.quantity, self.budget_pct, self.discount, self.start_ms]


@dataclass(frozen=True)
class Schedule:
    buys: tuple[Buy, ...]
    events: tuple[Event, ...] = ()
    currency: str = "USD"

    def __len__(self) -> int:
        return len(self.buys) + len(self.events)

    def to_json(self) -> dict:
        return {
            "currency": self.currency,
            "events": [b.to_json() for b in self.buys] + [e.to_json() for e in self.events],
        }

    @staticmethod
    def from_json(data: dict) -> Schedule:
        buys = tuple(Buy(*e[1:]) for e in data["events"] if e[0] == "buy")
        events = tuple(Event(*e) for e in data["events"] if e[0] != "buy")
        return Schedule(buys, events, data["currency"])

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.to_json()).encode()).hexdigest()[:16]


def _label(rng: random.Random, buys: tuple[Buy, ...]) -> str:
    op = rng.choices(OPS, [_OP_WEIGHTS[o] for o in OPS])[0]
    count = rng.choices((1, 2, 3), (6, 3, 1))[0]
    return f"{rng.choice(buys).id}:{op}:{count}:{rng.choice('qr')}"


def network_event(rng: random.Random, kind: str, buys: tuple[Buy, ...]) -> Event:
    label = _label(rng, buys)
    if kind == "repeat":
        return Event(kind, label[:-1] + "q", rng.choice((1, 200, 3_000, 20_000)))
    if kind == "delay":
        return Event(kind, label, rng.choice((500, 1_600, 4_000, 12_000, 60_000)))
    return Event(kind, label)


def world_event(rng: random.Random, kind: str, buys: tuple[Buy, ...]) -> Event:
    buy = rng.choice(buys)
    moment = f"{buy.id}:{rng.choice(('create:1:r', 'complete:1:q', 'charge:1:q', 'charge:1:r', 'complete:1:r'))}"
    if kind == "price":
        return Event(kind, moment, rng.choice((-50, -10, 10, 100)))
    if kind == "stock":
        return Event(kind, moment, rng.choice((0, 1, 2)))
    if kind == "skew":
        return Event(kind, rng.choice(("shop", "psp", "agent")), rng.choice((-3_600, -120, -20, 20, 120, 3_600)))
    if kind == "short_ship":
        return Event(kind, buy.sku, rng.choice((0, 1, 2)))
    if kind == "short_mandate":
        return Event(kind, buy.id, rng.choice((1, 5, 20)))
    if kind == "round":  # the card network takes only multiples of so many minor units
        return Event(kind, "psp", rng.choice((5, 10, 100)))
    return Event("cancel", moment)


def random_schedule(rng: random.Random, hostile_tricks: tuple[str, ...] = ()) -> Schedule:
    """One schedule from the general mix. Nothing here knows about the planted bugs.

    Each schedule switches on a random subset of fault kinds, so that some runs are pure and
    others are messy ("swarm testing").
    """
    buys = tuple(
        Buy(
            id=f"p{i + 1}",
            sku=rng.choice(SKUS),
            quantity=rng.choice((1, 2, 3, 7)),
            budget_pct=rng.choice((100, 120, 250, 400)),
            discount=rng.choice(("", "", "10OFF", "WELCOME20", "FIXED500")),
            start_ms=rng.choice((0, 100, 5_000)) * i,
        )
        for i in range(rng.choices((1, 2, 3), (6, 3, 1))[0])
    )
    kinds = [k for k in NETWORK + WORLD if rng.random() < 0.4] or ["lose"]
    events = []
    for _ in range(rng.randint(1, 8)):
        kind = rng.choice(kinds)
        make = network_event if kind in NETWORK else world_event
        events.append(make(rng, kind, buys))
    if hostile_tricks and rng.random() < 0.25:
        events.append(Event("hostile", "", rng.choice(hostile_tricks)))
    return Schedule(buys, tuple(dict.fromkeys(events)), rng.choice(CURRENCIES))


def small_schedules() -> list[Schedule]:
    """Every single message fault, and every pair of them, on the messages of one purchase."""
    buy = (Buy("p1", "rose", 3, 250, "10OFF"),)
    labels = [f"p1:{op}:{n}:{leg}" for op in ("create", "complete", "charge", "refund") for n in (1, 2) for leg in "qr"]
    single = [Event("lose", at) for at in labels]
    single += [Event("repeat", at, ms) for at in labels if at.endswith("q") for ms in (1, 3_000)]
    single += [Event("delay", at, ms) for at in labels for ms in (1_600, 12_000)]
    single += [Event("reorder", at) for at in labels]
    base = (Event("short_ship", "rose", 1),)  # makes the refund messages exist
    out = [Schedule(buy, (*base, e)) for e in single]
    out += [Schedule(buy, (*base, a, b)) for i, a in enumerate(single) for b in single[i + 1 :]]
    return out
