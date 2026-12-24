"""A one-page story of a dispute, built from the signed records and nothing else."""

from __future__ import annotations

import heapq
import html
import json
import time

from .crypto import SignatureError, sha256_b64u, verify_message
from .pricing import MINOR_DIGITS
from .rules import RULES
from .verdict import Verdict, judge

NAMES = {"shop": "Shop", "psp": "Payment provider", "agent": "Buyer's agent"}
MAX_ROWS = 40


def _events(evidence: dict) -> list[dict]:
    """Every send and receive that a verified record proves or claims."""
    out = []
    for item in evidence["records"]:
        message = {**item["message"], "body": item["message"]["body"].encode()}
        try:
            signer, created = verify_message(message, evidence["keys"])
        except SignatureError:
            continue
        body = json.loads(message["body"]) if message["body"] else {}
        ref = sha256_b64u(message["headers"]["signature"])[:10]
        out.append({**item, "signer": signer, "created": created, "body": body, "ref": ref, "sent": item["holder"] == signer})
    return out


def in_causal_order(evidence: dict) -> list[dict]:
    """Order events by cause, not by clock: a party's own order, and sending before receiving.

    The parties' clocks may be wrong, so their timestamps only break ties.
    """
    events = _events(evidence)
    after: dict[int, list[int]] = {i: [] for i in range(len(events))}
    waits = [0] * len(events)
    last: dict[str, int] = {}
    sent: dict[str, int] = {}
    for i, e in enumerate(events):
        if e["sent"]:
            sent.setdefault(e["ref"], i)
    for i, e in enumerate(events):
        for before in (last.get(e["holder"]), None if e["sent"] else sent.get(e["ref"])):
            if before is not None:
                after[before].append(i)
                waits[i] += 1
        last[e["holder"]] = i
    ready = [(events[i]["created"], i) for i in range(len(events)) if not waits[i]]
    heapq.heapify(ready)
    out = []
    while ready:
        _, i = heapq.heappop(ready)
        out.append(events[i])
        for j in after[i]:
            waits[j] -= 1
            if not waits[j]:
                heapq.heappush(ready, (events[j]["created"], j))
    return out


def _money(amount: int, currency: str) -> str:
    digits = MINOR_DIGITS.get(currency, 2)
    return f"{amount / 10**digits:.{digits}f} {currency}"


def _clock(seconds: int) -> str:
    return time.strftime("%H:%M:%S", time.gmtime(seconds))


def _say(e: dict) -> str:
    message, body = e["message"], e["body"]
    path = message.get("path", "")
    if path.endswith("/complete"):
        return "signs the mandates and asks the shop to complete the checkout"
    if path.endswith("/cancel"):
        return "asks the shop to cancel"
    if path == "/checkout-sessions":
        return "asks for a checkout"
    if path == "/charges":
        return f"asks the provider to charge {_money(body['amount'], body['currency'])} (key {message['headers']['idempotency-key'][-12:]})"
    if path == "/refunds":
        return f"asks the provider to refund {body['amount']} minor units of {body['charge_id']}"
    if path == "/webhooks/orders":
        done = sum(line["quantity"]["fulfilled"] for line in body["line_items"])
        asked = sum(line["quantity"]["total"] for line in body["line_items"])
        return f"reports the order: {done} of {asked} units sent" if body["fulfillment"]["events"] else "reports the order as placed"
    if path:
        return ""
    if "charge_id" in body and body.get("status") == "succeeded":
        return f"signs a receipt: charged {_money(body['amount'], body['currency'])} as {body['charge_id']}"
    if "refund_id" in body:
        return f"signs a refund receipt for {body['amount']} minor units"
    if body.get("status") == "declined":
        return f"signs a refusal: {body['error']}"
    if "line_items" in body and "status" in body:
        total = next(t["amount"] for t in body["totals"] if t["type"] == "total")
        return f"signs the checkout: {body['status'].replace('_', ' ')}, total {_money(total, body['currency'])}"
    return ""


def rows(evidence: dict) -> list[dict]:
    """One row per signed message, with whether anyone else can show they got it."""
    got = {e["ref"] for e in _events(evidence) if not e["sent"]}
    out, seen = [], set()
    for e in in_causal_order(evidence):
        text = _say(e)
        if text and e["ref"] not in seen:
            seen.add(e["ref"])
            out.append({"who": e["signer"], "clock": e["created"], "what": text, "ref": e["ref"], "received": e["ref"] in got})
    return out


def render_text(evidence: dict, verdict: Verdict | None = None) -> str:
    verdict = verdict or judge(evidence)
    lines = ["VERDICT"]
    for b in verdict.breaches:
        cited = f" [records {', '.join(b.records)}]" if b.records else ""
        lines += [f"  {NAMES[b.party]} broke the rule: {RULES[b.rule]}", f"    {b.reason}{cited}"]
    if not verdict.breaches:
        lines.append("  The signed records show no broken money rule.")
    lines += ["", "TIMELINE (order of cause; clocks are the parties' own)"]
    table = rows(evidence)
    for row in table[:MAX_ROWS]:
        note = "" if row["received"] else "  <- no proof that it arrived"
        lines.append(f"  {_clock(row['clock'])}  {row['ref']}  {NAMES[row['who']]} {row['what']}{note}")
    if len(table) > MAX_ROWS:
        lines.append(f"  ... and {len(table) - MAX_ROWS} more signed messages")
    lines.append(f"\n{verdict.ignored} record(s) ignored because the signature does not match the content.")
    return "\n".join(lines)


_STYLE = """
body{font:15px/1.45 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#1c1f24;background:#fff}
h1{font-size:1.35rem;margin:0 0 1rem}h2{font-size:1rem;margin:1.5rem 0 .4rem}
.breach{border-left:4px solid #b3261e;padding:.4rem .8rem;margin:.5rem 0;background:#fbf1f0}
.none{border-left:4px solid #2e7d4f;padding:.4rem .8rem;background:#eff7f2}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.3rem .5rem;border-bottom:1px solid #dfe2e6;vertical-align:top}
code{font-size:.85em}tr.cited{background:#fbf1f0}.lost{color:#8a4b00}
"""


def render_html(evidence: dict, title: str) -> str:
    """The same page for a browser: one file, no scripts."""
    verdict, esc = judge(evidence), html.escape
    cited = {r for b in verdict.breaches for r in b.records}
    parts = [f"<!doctype html><html lang=en><meta charset=utf-8><title>{esc(title)}</title><style>{_STYLE}</style><h1>{esc(title)}</h1>"]
    for b in verdict.breaches:
        refs = "".join(f" <code>{esc(r)}</code>" for r in b.records)
        parts.append(f"<div class=breach><b>{NAMES[b.party]}</b> broke the rule: {esc(RULES[b.rule])}<br>{esc(b.reason)}{refs}</div>")
    if not verdict.breaches:
        parts.append("<div class=none>The signed records show no broken money rule.</div>")
    parts.append("<h2>What the signed records show</h2><table><tr><th>Signer's clock<th>Who<th>What<th>Record")
    table = rows(evidence)
    for row in table[:MAX_ROWS]:
        lost = "" if row["received"] else " <span class=lost>(no proof that it arrived)</span>"
        mark = " class=cited" if row["ref"] in cited else ""
        parts.append(f"<tr{mark}><td>{_clock(row['clock'])}<td>{NAMES[row['who']]}<td>{esc(row['what'])}{lost}<td><code>{esc(row['ref'])}</code>")
    parts.append(f"</table><p>{verdict.ignored} record(s) ignored because the signature does not match the content. ")
    parts.append("This page names which party broke a technical rule. It is not a legal finding.</p></html>")
    return "".join(parts)
