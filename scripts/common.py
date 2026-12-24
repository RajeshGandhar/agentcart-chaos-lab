"""Shared by the measuring scripts: pinned checkouts, local servers and result files."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CACHE, RESULTS = ROOT / ".cache", ROOT / "results"
sys.path.insert(0, str(ROOT))

from agentcart.net import control, free_ports, send  # noqa: E402


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def fetch(repo: str, commit: str, name: str) -> Path:
    """A clean checkout of `repo` at exactly `commit`, kept in .cache/."""
    folder = CACHE / name
    if not (folder / ".git").exists():
        git("clone", "--quiet", "-c", "core.autocrlf=false", repo, str(folder))
    if git("-C", str(folder), "rev-parse", "HEAD") != commit:
        git("-C", str(folder), "fetch", "--quiet", "origin")
        git("-C", str(folder), "checkout", "--quiet", commit)
    if git("-C", str(folder), "status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(f"{folder} has local changes. It must be used unmodified.")
    return folder


@contextmanager
def running(*commands: list[str], ready: tuple[str, ...], cwd: Path = ROOT, log: Path | None = None) -> Iterator[None]:
    """Run servers until the block ends. Waits until every `ready` URL answers."""
    out = log.open("w", encoding="utf-8") if log else None
    servers = [subprocess.Popen(c, cwd=cwd, stdout=out, stderr=out) for c in commands]
    try:
        for _ in range(300):
            if all(send(url, "GET", b"", {}, 2) for url in ready):
                break
            if any(s.poll() is not None for s in servers):
                raise RuntimeError(f"a server stopped at once: {commands}")
            time.sleep(0.1)
        else:
            raise TimeoutError(f"no answer from {ready}")
        yield
    finally:
        for server in servers:
            server.terminate()
        for server in servers:
            server.wait(timeout=10)
        if out:
            out.close()


@contextmanager
def storefront(data: Path, secret: str = "local", bugs: tuple[str, ...] = ()) -> Iterator[dict[str, str]]:
    """The reference shop and its provider as processes, for outside clients. Yields their addresses."""
    ports = dict(zip(("shop", "psp", "hub"), free_ports(3), strict=True))
    url = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
    run = [sys.executable, "-m"]
    flags = [x for bug in bugs for x in ("--bug", bug)]
    commands = (
        [*run, "agentcart.net", "proxy", "--port", str(ports["hub"]), "--speed", "10", "--peer", f"psp={url['psp']}"],
        [*run, "agentcart.net", "psp", "--port", str(ports["psp"]), "--hub", url["hub"], "--speed", "10"],
        [*run, "agentcart.storefront", "--port", str(ports["shop"]), "--hub", url["hub"], "--data", str(data), "--secret", secret, *flags],
    )  # fmt: skip
    with running(*commands, ready=(f"{url['shop']}/.well-known/ucp", f"{url['psp']}/_test/ledger", f"{url['hub']}/_test/log")):
        control(url["psp"], "reset", {"psp_options": {"test_cards": True}})
        yield url


def save(name: str, data: Any) -> None:
    path = RESULTS / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
