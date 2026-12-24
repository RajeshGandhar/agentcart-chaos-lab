"""Start the four processes, run a schedule through them, and bring back what happened."""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import asdict, dataclass

from .crypto import make_key
from .faults import Schedule
from .net import control, free_ports
from .rules import Violation, check
from .sim import PARTY_NAMES, intents_of

IMMEDIATE = {"skew": None, "short_ship": "shop", "hostile": "shop", "round": "psp"}


@dataclass
class Outcome:
    violations: list[Violation]
    evidence: dict
    purchases: dict[str, str]
    log: list[str]
    settled: bool

    @property
    def broken(self) -> set[str]:
        return {v.rule for v in self.violations}


class Lab:
    """Use as a context manager: the processes stop when it ends."""

    def __init__(self, speed: float = 5.0) -> None:
        self.speed = speed
        self.processes: list[subprocess.Popen] = []

    def __enter__(self) -> Lab:
        hub, *ports = free_ports(4)
        self.urls = {n: f"http://127.0.0.1:{p}" for n, p in zip(("shop", "psp", "agent"), ports, strict=True)}
        self.hub = f"http://127.0.0.1:{hub}"
        self._start("proxy", hub, *(x for n, u in self.urls.items() for x in ("--peer", f"{n}={u}")))
        for name, port in zip(self.urls, ports, strict=True):
            self._start(name, port, "--hub", self.hub)
        for url in (self.hub, *self.urls.values()):
            self._wait_for(url)
        return self

    def _start(self, role: str, port: int, *extra: str) -> None:
        command = [sys.executable, "-m", "agentcart.net", role, "--port", str(port), "--speed", str(self.speed), *extra]
        self.processes.append(subprocess.Popen(command))

    def _wait_for(self, url: str) -> None:
        for _ in range(200):
            try:
                control(url, "busy" if url != self.hub else "log")
                return
            except ConnectionError:
                time.sleep(0.05)
        raise TimeoutError(f"{url} did not start")

    def __exit__(self, *exc: object) -> None:
        for process in self.processes:
            process.terminate()
        for process in self.processes:
            process.wait(timeout=10)

    def run(self, schedule: Schedule, bugs: frozenset[str] | set[str] = frozenset(), limit_s: float = 60) -> Outcome:
        for url in self.urls.values():
            control(url, "reset", {"bugs": sorted(bugs), "currency": schedule.currency})
        buys = intents_of(schedule)
        timed = [e.to_json() for e in schedule.events if e.kind not in (*IMMEDIATE, "short_mandate")]
        control(self.hub, "reset", {"events": timed, "skus": {i.id: i.sku for _, i in buys}})
        for event in schedule.events:
            if event.kind in IMMEDIATE:
                control(self.urls[IMMEDIATE[event.kind] or event.at], "event", dict(kind=event.kind, at=event.at, value=event.value))
        for start, intent in buys:
            control(self.urls["agent"], "event", {"kind": "buy", "value": [start, asdict(intent)]})
        settled = self._settle(limit_s)
        state = {name: control(url, "state") for name, url in self.urls.items()}
        jwks = {n: make_key(n).jwk for n in PARTY_NAMES}
        evidence = {
            "statement": state["psp"]["statement"],
            "records": [r for s in state.values() for r in s["records"]],
            "keys": jwks,
        }
        violations = check(state["psp"]["ledger"], state["shop"]["orders"], jwks)
        return Outcome(violations, evidence, state["agent"]["purchases"], control(self.hub, "log")["log"], settled)

    def _settle(self, limit_s: float) -> bool:
        """Wait until no process has work left, three looks in a row."""
        calm, end = 0, time.monotonic() + limit_s
        while time.monotonic() < end:
            time.sleep(0.03)
            busy = sum(control(u, "busy")["busy"] for u in self.urls.values()) + control(self.hub, "log")["busy"]
            calm = 0 if busy else calm + 1
            if calm == 3:
                return True
        return False
