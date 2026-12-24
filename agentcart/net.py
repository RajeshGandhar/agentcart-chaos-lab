"""The same parties as separate processes that talk HTTP, with a chaos proxy between them.

    python -m agentcart.net shop  --port 9001 --hub http://127.0.0.1:9000
    python -m agentcart.net proxy --port 9000 --peer shop=http://127.0.0.1:9001 ...

Everything binds to 127.0.0.1. Control routes under /_test exist only for the lab.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from .agent import Intent
from .crypto import SignatureError, verify_message
from .evidence import records_of
from .faults import Event
from .runtime import Call, Message, Party, Reply, Request, Sleep, Spawn, Task, dumps, reply_message, request_message
from .sim import LATENCY_MS, REORDER_LIMIT_MS, START_S, build_parties

TRACE, SECRET = "x-chaos-trace", "x-chaos-secret"
LAB_SECRET = "local-lab"  # guards test routes against stray local requests; not a credential
FOREVER_MS = 90_000

SIGNED_HEADERS = ("ucp-agent", "idempotency-key", "content-digest", "content-type", "signature-input", "signature")


def send(url: str, method: str, body: bytes, headers: dict[str, str], timeout: float) -> tuple[int, dict, bytes] | None:
    """One HTTP exchange. None if the peer does not answer in time or closes the connection."""
    parts = urlsplit(url)
    host = "127.0.0.1" if parts.hostname == "localhost" else parts.hostname  # skips a slow IPv6 attempt
    connection = http.client.HTTPConnection(host, parts.port, timeout=max(timeout, 0.001))
    try:
        connection.request(method, parts.path or "/", body or None, headers)
        response = connection.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that hung up is normal here: that is what a lost reply looks like."""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: Any

    def _serve(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        answer = self.app.serve(self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, body)
        if answer is None:  # a lost message: hang up without a word
            self.close_connection = True
            return
        status, headers, data = answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _serve

    def log_message(self, *args: Any) -> None:
        pass


def listen(app: Any, port: int) -> QuietServer:
    server = QuietServer(("127.0.0.1", port), type("Bound", (Handler,), {"app": app}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Clock:
    """Shared fast-forward: `speed` virtual milliseconds pass per real one."""

    def __init__(self, speed: float, start_s: int = START_S) -> None:
        self.speed, self.start_s, self.zero = speed, start_s, time.monotonic()

    def ms(self) -> int:
        return self.start_s * 1000 + int((time.monotonic() - self.zero) * 1000 * self.speed)

    def sleep(self, ms: float) -> None:
        time.sleep(max(ms, 0) / 1000 / self.speed)


class Host:
    """Runs one party behind HTTP. One lock gives the party the same atomic steps as the simulator."""

    def __init__(self, name: str, hub: str, speed: float) -> None:
        self.name, self.hub, self.clock = name, hub, Clock(speed)
        self.lock = threading.Lock()
        self.busy = 0
        self.epoch = 0
        self.reset({})

    def reset(self, options: dict) -> None:
        with self.lock:
            self.epoch += 1
            self.busy = 0
            self.clock.zero = time.monotonic()
            shop, psp, agent = build_parties(
                frozenset(options.get("bugs", ())), options.get("currency", "USD"), deterministic=False,
                psp_options=options.get("psp_options"),
            )
            self.party: Party = {"shop": shop, "psp": psp, "agent": agent}[self.name]
            self.party.clock_ms = self.clock.ms

    # --- driving the generators ---------------------------------------------------------------

    def drive(self, task: Task, trace: str) -> Any:
        value, epoch = None, self.epoch
        while True:
            with self.lock:
                if epoch != self.epoch:
                    return None  # the lab has started another run
                try:
                    effect = task.send(value)
                except StopIteration as stop:
                    return stop.value
            value = None
            if isinstance(effect, Spawn):
                self.spawn(effect.task, trace)
            elif isinstance(effect, Sleep):
                self.clock.sleep(effect.ms)
            else:
                value = self.call(effect, trace)

    def spawn(self, task: Task, trace: str) -> None:
        epoch = self.epoch
        with self.lock:
            self.busy += 1

        def work() -> None:
            try:
                self.drive(task, trace)
            finally:
                with self.lock:
                    if epoch == self.epoch:
                        self.busy -= 1

        threading.Thread(target=work, daemon=True).start()

    def call(self, call: Call, trace: str) -> Reply | None:
        party, started = self.party, self.clock.ms()
        message = request_message(call, self.name, party.key, trace, party.now(), dumps(call.body))
        with self.lock:
            party.journal.append(("sent", message))
        wire = message.wire
        answer = send(
            f"{self.hub}/to/{call.dst}{call.path}", call.method, wire["body"], {**wire["headers"], TRACE: trace},
            call.timeout_ms / 1000 / self.clock.speed,
        )  # fmt: skip
        reply = self.accept(answer, call, message) if answer else None
        if reply is None:  # wait out the timeout, as a client does that cannot tell why
            self.clock.sleep(call.timeout_ms - (self.clock.ms() - started))
        return reply

    def accept(self, answer: tuple[int, dict, bytes], call: Call, request: Message) -> Reply | None:
        status, headers, body = answer
        signed = {k: headers[k] for k in ("content-digest", "content-type", "signature-input", "signature") if k in headers}
        wire = {"status": status, "headers": signed, "body": body}
        try:
            signer, _ = verify_message(wire, self.party.jwks)
        except SignatureError:
            return None
        if signer != call.dst:
            return None
        with self.lock:
            self.party.journal.append(("received", Message(signer, self.name, call.op, request.trace, 0, wire, None)))
        return Reply(status, json.loads(body))

    # --- serving ------------------------------------------------------------------------------

    def serve(self, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes] | None:
        if path.startswith("/_test/"):
            return self.control(path, headers, body)
        wire_headers = {k: headers[k] for k in SIGNED_HEADERS if k in headers}
        wire = {"method": method, "authority": f"{self.name}.test", "path": path, "headers": wire_headers, "body": body}
        try:
            sender, _ = verify_message(wire, self.party.jwks)
        except SignatureError as error:
            return 401, {"content-type": "application/json"}, dumps({"error": "signature_invalid", "detail": str(error)})
        trace = headers.get(TRACE, "-")
        message = Message(sender, self.name, "", trace, 0, wire, None)
        party = self.party
        with self.lock:
            self.busy += 1
            epoch = self.epoch
            party.journal.append(("received", message))
        try:
            request = Request(sender, method, path, json.loads(body) if body else {}, headers.get("idempotency-key"))
            reply = self.drive(party.handle(request), trace)
            if reply is None:
                return None
            answer = reply_message(reply, message, party.key, party.now())
            with self.lock:
                party.journal.append(("sent", answer))
            return reply.status, answer.wire["headers"], answer.wire["body"]
        finally:
            with self.lock:
                if epoch == self.epoch:
                    self.busy -= 1

    def control(self, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes]:
        if path == "/_test/ledger" and self.name == "psp":  # test money, read only
            rows = [{k: e.get(k) for k in ("checkout_id", "amount")} for e in self.party.ledger if e["kind"] == "charge"]
            return 200, {"content-type": "application/json"}, dumps({"charges": rows})
        if headers.get(SECRET) != LAB_SECRET:
            return 403, {}, b""
        data, out = json.loads(body or b"{}"), {}
        if path == "/_test/reset":
            self.reset(data)
        elif path == "/_test/event":
            self.world_event(data["kind"], data.get("at", ""), data.get("value"))
        elif path == "/_test/busy":
            out = {"busy": self.busy}
        elif path == "/_test/state":
            with self.lock:
                out = {"records": records_of(self.name, self.party)}
                if self.name == "psp":
                    out |= {"ledger": self.party.ledger, "statement": self.party.statement()}
                if self.name == "shop":
                    out["orders"] = list(self.party.orders.values())
                if self.name == "agent":
                    out["purchases"] = {k: p.status for k, p in self.party.purchases.items()}
        return 200, {"content-type": "application/json"}, dumps(out)

    def world_event(self, kind: str, at: str, value: Any) -> None:
        party = self.party
        if kind == "buy":
            start, intent = value
            self.spawn(_after(start, party.buy(Intent(**intent))), intent["id"])
        elif kind == "cancel":
            self.spawn(party.change_of_mind(at), at)
        elif kind == "skew":
            party.skew_s += value
        elif kind == "round":
            party.payable_step = value
        elif kind == "short_ship":
            party.short_ship[at] = value
        elif kind == "hostile":
            party.hostile = value
        elif kind == "price":
            party.products[at].price = max(1, party.products[at].price * (100 + value) // 100)
        elif kind == "stock":
            party.products[at].stock = min(party.products[at].stock, value)


def _after(ms: int, task: Task) -> Task:
    yield Sleep(ms)
    return (yield from task)


_OPS = (
    (r"/catalog/search$", "search"), (r"/checkout-sessions$", "create"), (r"/complete$", "complete"),
    (r"/cancel$", "cancel"), (r"/checkout-sessions/[^/]+$", "get"), (r"/charges$", "charge"),
    (r"/refunds$", "refund"), (r"/webhooks/orders$", "hook"),
)  # fmt: skip


def op_of(path: str) -> str:
    return next((op for pattern, op in _OPS if re.search(pattern, path)), "other")


class Proxy:
    """Stands between all parties and applies a schedule to real HTTP traffic."""

    def __init__(self, peers: dict[str, str], speed: float) -> None:
        self.peers, self.clock = peers, Clock(speed)
        self.lock = threading.Condition()
        self.reset({})

    def reset(self, data: dict) -> None:
        with self.lock:
            self.faults: dict[str, list[Event]] = {}
            for raw in data.get("events", ()):
                event = Event(*raw)
                self.faults.setdefault(event.at, []).append(event)
            self.skus = data.get("skus", {})
            self.seen: Counter = Counter()
            self.delivered: Counter = Counter()
            self.busy = 0
            self.log: list[str] = []

    def serve(self, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes] | None:
        if path.startswith("/_test/"):
            if headers.get(SECRET) != LAB_SECRET:
                return 403, {}, b""
            if path == "/_test/reset":
                self.reset(json.loads(body))
            return 200, {"content-type": "application/json"}, dumps({"busy": self.busy, "log": self.log})
        _, _, to, rest = path.split("/", 3)
        rest, trace = f"/{rest}", headers.get(TRACE, "p1")
        label = f"{trace}:{op_of(rest)}"
        with self.lock:
            self.busy += 1
        try:
            forward = lambda: self._forward(to, method, rest, headers, body)  # noqa: E731
            if not self._leg(label, "q", to, trace, forward):
                return None
            answer = forward()
            sender = re.search(r"https://(\w+)\.test", headers.get("ucp-agent", ""))
            if answer is None or not self._leg(label, "r", sender.group(1) if sender else "?", trace, None):
                return None
            keep = ("content-type", "content-digest", "signature-input", "signature")
            return answer[0], {k: answer[1][k] for k in keep if k in answer[1]}, answer[2]
        finally:
            with self.lock:
                self.busy -= 1

    def _forward(self, to: str, method: str, path: str, headers: dict, body: bytes) -> tuple[int, dict, bytes] | None:
        passed = {k: v for k, v in headers.items() if k not in ("host", "content-length", "connection", "accept-encoding")}
        with self.lock:
            self.delivered[to] += 1
            self.lock.notify_all()
        return send(f"{self.peers[to]}{path}", method, body, passed, FOREVER_MS / 1000 / self.clock.speed)

    def _leg(self, label: str, leg: str, to: str, trace: str, forward: Any) -> bool:
        """Apply the faults for one message. False means the message is lost."""
        with self.lock:
            self.seen[label, leg] += 1
            name = f"{label}:{self.seen[label, leg]}:{leg}"
            events = self.faults.get(name, ())
            self.log.append(name)
        wait, alive, hold = LATENCY_MS, True, False
        for event in events:
            if event.kind == "lose":
                alive = False
            elif event.kind == "delay":
                wait += event.value
            elif event.kind == "repeat" and forward:
                self._later(event.value, forward)
            elif event.kind == "reorder":
                hold = True
            elif event.kind in ("price", "stock", "cancel"):
                target = "agent" if event.kind == "cancel" else "shop"
                at = trace if event.kind == "cancel" else self.skus.get(trace, "rose")
                control(self.peers[target], "event", {"kind": event.kind, "at": at, "value": event.value})
        if not alive:
            return False
        if hold:
            with self.lock:
                before = self.delivered[to]
                self.lock.wait_for(lambda: self.delivered[to] > before, REORDER_LIMIT_MS / 1000 / self.clock.speed)
        self.clock.sleep(wait)
        return True

    def _later(self, ms: int, forward: Any) -> None:
        with self.lock:
            self.busy += 1

        def work() -> None:
            self.clock.sleep(ms)
            forward()
            with self.lock:
                self.busy -= 1

        threading.Thread(target=work, daemon=True).start()


def control(url: str, action: str, data: dict | None = None) -> dict:
    """Use a lab control route. Raises if the process does not answer."""
    answer = send(f"{url}/_test/{action}", "POST", dumps(data or {}), {SECRET: LAB_SECRET, "content-type": "application/json"}, 10)
    if answer is None or answer[0] != 200:
        raise ConnectionError(f"{url} did not answer /_test/{action}")
    return json.loads(answer[2])


def free_ports(count: int) -> list[int]:
    sockets = [socket.create_server(("127.0.0.1", 0)) for _ in range(count)]
    ports = [s.getsockname()[1] for s in sockets]
    for s in sockets:
        s.close()
    return ports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("shop", "psp", "agent", "proxy"))
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--hub", default="")
    parser.add_argument("--peer", action="append", default=[], help="name=url, for the proxy")
    parser.add_argument("--speed", type=float, default=10.0)
    args = parser.parse_args()
    if args.role == "proxy":
        app: Any = Proxy(dict(p.split("=", 1) for p in args.peer), args.speed)
    else:
        app = Host(args.role, args.hub, args.speed)
    listen(app, args.port)
    threading.Event().wait()


if __name__ == "__main__":
    main()
