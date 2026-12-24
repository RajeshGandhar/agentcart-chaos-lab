"""What the shop, the payment provider and the agent have in common.

A party is ordinary code with no sockets and no clock of its own. Handlers are generators:
they yield Call, Sleep or Spawn and are resumed with the result. The simulator (sim.py) and
the HTTP host (net.py) both drive the same generators, so there is one implementation of
each party, not two.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from typing import Any

from .crypto import Key, sign_message

LEEWAY_S = 30  # clock difference every verifier tolerates
CALL_TIMEOUT_MS = 2_000


@dataclass(slots=True)
class Call:
    """Send a request to another party. Resumes with a Reply, or None after the timeout."""

    dst: str
    op: str  # short name used to address faults: create, complete, charge, ...
    method: str
    path: str
    body: dict | None = None
    idem: str | None = None
    timeout_ms: int = CALL_TIMEOUT_MS


@dataclass(slots=True)
class Sleep:
    ms: int


@dataclass(slots=True)
class Spawn:
    """Start a background task and carry on at once."""

    task: Generator


@dataclass(slots=True)
class Request:
    sender: str
    method: str
    path: str
    body: dict
    idem: str | None = None
    ap2: bool = True  # whether the AP2 extension was negotiated for this request
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Reply:
    status: int
    body: dict

    @property
    def ok(self) -> bool:
        return self.status < 300


Task = Generator[Any, Any, Any]


def rfc3339(seconds: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def dumps(body: Any) -> bytes:
    return json.dumps(body, separators=(",", ":")).encode() if body is not None else b""


class Message:
    """One request or response, signed by its sender the first time someone looks.

    Signing on demand keeps 50,000 simulated schedules cheap. The nonce is deterministic
    there, so the signature is the same bytes whenever it is made.
    """

    __slots__ = ("_key", "_signed", "_wire", "created", "op", "sender", "to", "trace")

    def __init__(self, sender: str, to: str, op: str, trace: str, created: int, wire: dict, key: Key | None):
        self.sender, self.to, self.op, self.trace, self.created = sender, to, op, trace, created
        self._wire, self._key, self._signed = wire, key, key is None

    @property
    def wire(self) -> dict:
        if not self._signed:
            sign_message(self._wire, self._key, self.created)
            self._signed = True
        return self._wire


def request_message(call: Call, sender: str, key: Key, trace: str, created: int, body: bytes) -> Message:
    headers = {"ucp-agent": f'profile="https://{sender}.test/profile"'}
    if call.idem:
        headers["idempotency-key"] = call.idem
    wire = {
        "method": call.method,
        "authority": f"{call.dst}.test",
        "path": call.path,
        "headers": headers,
        "body": body,
    }
    return Message(sender, call.dst, call.op, trace, created, wire, key)


def reply_message(reply: Reply, request: Message, key: Key, created: int) -> Message:
    wire = {"status": reply.status, "headers": {}, "body": dumps(reply.body)}
    return Message(request.to, request.sender, request.op, request.trace, created, wire, key)


class Party:
    """Base class: identity, clock, journal and planted bugs."""

    name = "party"

    def __init__(self, key: Key, jwks: dict[str, dict], bugs: frozenset[str] = frozenset()) -> None:
        self.key, self.jwks, self.bugs = key, jwks, bugs
        self.clock_ms: Callable[[], int] = lambda: 0  # set by the host
        self.skew_s = 0
        self.journal: list[tuple[str, Message]] = []  # ("sent" | "received", message)
        self._ids = 0

    def now(self) -> int:
        """This party's own idea of the time, in seconds."""
        return self.clock_ms() // 1000 + self.skew_s

    def new_id(self, prefix: str) -> str:
        self._ids += 1
        return f"{prefix}_{self._ids}"

    def handle(self, request: Request) -> Task:
        raise NotImplementedError


def call_until_answered(make: Callable[[], Call], tries: int, first_wait_ms: int = 500) -> Task:
    """Repeat a call, unchanged, until some reply arrives. None if it never does."""
    wait = first_wait_ms
    for _ in range(tries):
        reply = yield make()
        if reply is not None and reply.status < 500:
            return reply
        yield Sleep(wait)
        wait = min(wait * 2, 8_000)
    return None
