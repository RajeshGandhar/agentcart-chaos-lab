"""AP2 v0.2 mandates and receipts, and UCP's merchant authorization.

Mandates are delegate SD-JWT chains: an open mandate signed for the user by a trusted
surface, then a closed mandate signed by the agent key that the open one names. The
official AP2 SDK accepts these tokens; see tests/test_ap2_interop.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from .crypto import Key, SignatureError, b64u, jcs, jws_sign, jws_verify, sha256_b64u, unb64u

MERCHANT = {"id": "shop", "name": "Reference Shop", "website": "https://shop.test"}


class MandateError(ValueError):
    """A mandate is unusable. `code` is the UCP or AP2 error code."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


def _public_jwk(jwk: dict) -> dict:
    return {k: jwk[k] for k in ("kty", "crv", "x", "y")}


def _disclose(claims: dict, salt: str) -> tuple[str, str]:
    disclosure = b64u(jcs([sha256_b64u(salt)[:22], claims]))
    return disclosure, sha256_b64u(disclosure)


def _sd_jwt(claims: dict, key: Key, salt: str, typ: str, extra: dict) -> str:
    disclosure, digest = _disclose(claims, salt)
    payload = {**extra, "_sd_alg": "sha-256", "delegate_payload": [{"...": digest}]}
    return f"{jws_sign(jcs(payload), key, typ=typ)}~{disclosure}~"


def open_mandate(claims: dict, agent_jwk: dict, user_key: Key, iat: int, exp: int, salt: str) -> str:
    claims = {**claims, "cnf": {"jwk": _public_jwk(agent_jwk)}, "iat": iat, "exp": exp}
    return _sd_jwt(claims, user_key, salt, "dc+sd-jwt", {"iss": "https://trusted-surface.test", "iat": iat})


def close_mandate(open_token: str, claims: dict, agent_key: Key, aud: str, nonce: str, iat: int) -> str:
    """Append the agent's closed mandate and return the whole chain."""
    extra = {"iat": iat, "aud": aud, "nonce": nonce, "sd_hash": sha256_b64u(open_token)}
    return f"{open_token}~{_sd_jwt(claims, agent_key, nonce + aud, 'kb+sd-jwt', extra)}"


@dataclass(frozen=True)
class Chain:
    open: dict
    closed: dict
    open_ref: str  # hash of the open mandate: identifies one purchase intent
    closed_ref: str  # hash of the closed mandate: what a receipt refers to
    signed_at: int


def _open_sd_jwt(token: str, jwk: dict) -> tuple[dict, dict]:
    jwt, disclosure, _ = token.split("~")
    _, payload = jws_verify(jwt, jwk)
    if payload["delegate_payload"][0]["..."] != sha256_b64u(disclosure):
        raise SignatureError("disclosure does not match its digest")
    return payload, json.loads(unb64u(disclosure))[1]


@lru_cache(maxsize=1024)
def _read_chain(token: str, user_x: str, user_y: str) -> Chain:
    first, second = token.split("~~")
    open_token, closed_token = first + "~", second
    _, opened = _open_sd_jwt(open_token, {"x": user_x, "y": user_y})
    outer, closed = _open_sd_jwt(closed_token, opened["cnf"]["jwk"])
    if outer["sd_hash"] != sha256_b64u(open_token):
        raise SignatureError("closed mandate is bound to another open mandate")
    return Chain(opened, closed, sha256_b64u(open_token), sha256_b64u(closed_token), outer["iat"])


def read_chain(token: str, user_jwk: dict) -> Chain:
    """Check signatures and binding only. Time and constraints are the caller's question."""
    try:
        return _read_chain(token, user_jwk["x"], user_jwk["y"])
    except (SignatureError, ValueError, KeyError, IndexError, TypeError) as error:
        raise MandateError("mandate_invalid_signature", str(error)) from error


def check_time(chain: Chain, now: int, leeway: int) -> None:
    if now > chain.open["exp"] + leeway:
        raise MandateError("mandate_expired", f"expired at {chain.open['exp']}, now {now}")


def _constraint(claims: dict, kind: str) -> dict | None:
    return next((c for c in claims["constraints"] if c["type"] == kind), None)


def payment_problems(chain: Chain) -> list[str]:
    """Where a closed payment mandate breaks its open mandate's constraints."""
    problems, closed = [], chain.closed
    amount = closed["payment_amount"]
    limit = _constraint(chain.open, "payment.amount_range")
    if limit and amount["currency"] != limit["currency"]:
        problems.append("currency")
    if limit and not limit.get("min", 0) <= amount["amount"] <= limit["max"]:
        problems.append("amount")
    payees = _constraint(chain.open, "payment.allowed_payees")
    if payees and closed["payee"]["id"] not in {p["id"] for p in payees["allowed"]}:
        problems.append("payee")
    return problems


def goods_problems(chain: Chain, goods: dict[str, int]) -> list[str]:
    """Where a bag of goods breaks an open checkout mandate's line item constraint."""
    wanted = _constraint(chain.open, "checkout.line_items")
    if not wanted:
        return []
    left, problems = dict(goods), []
    for need in wanted["items"]:
        allowed = {item["id"] for item in need["acceptable_items"]}
        match = next((s for s, n in left.items() if s in allowed and n == need["quantity"]), None)
        if match is None:
            problems.append(f"requirement {need['id']} is not met")
        else:
            del left[match]
    return problems + [f"{sku} was not asked for" for sku in left]


def goods_of(checkout: dict) -> dict[str, int]:
    bag: dict[str, int] = {}
    for line in checkout["line_items"]:
        bag[line["item"]["id"]] = bag.get(line["item"]["id"], 0) + line["quantity"]
    return bag


def total_of(checkout: dict) -> int:
    return next(t["amount"] for t in checkout["totals"] if t["type"] == "total")


def signed_lines(checkout: dict) -> list[tuple[str, int, int]]:
    """Item, quantity and price of each line."""
    return [(line["item"]["id"], line["quantity"], total_of(line)) for line in checkout["line_items"]]


def fair_price(checkout: dict, sent: dict[str, int]) -> int:
    """What the units sent are worth at the signed prices, each line rounded up."""
    return sum(-(-paid * min(sent.get(sku, 0), units) // units) for sku, units, paid in signed_lines(checkout))


# --- UCP merchant authorization ---------------------------------------------------------


def authorize_checkout(checkout: dict, key: Key) -> dict:
    """Add ap2.merchant_authorization: a detached JWS over the checkout without `ap2`."""
    bare = {k: v for k, v in checkout.items() if k != "ap2"}
    head, _, signature = jws_sign(jcs(bare), key).split(".")
    return {**bare, "ap2": {"merchant_authorization": f"{head}..{signature}"}}


def checkout_jwt(checkout: dict) -> str:
    """Put the payload back into the detached JWS: that is AP2's `checkout_jwt`."""
    head, _, signature = checkout["ap2"]["merchant_authorization"].split(".")
    bare = {k: v for k, v in checkout.items() if k != "ap2"}
    return f"{head}.{b64u(jcs(bare))}.{signature}"


def verify_checkout(checkout: dict, shop_jwk: dict) -> None:
    try:
        jws_verify(checkout_jwt(checkout), shop_jwk)
    except KeyError as error:
        raise MandateError("merchant_authorization_missing") from error
    except (SignatureError, ValueError) as error:
        raise MandateError("merchant_authorization_invalid", str(error)) from error


# --- Receipts ---------------------------------------------------------------------------


def receipt(key: Key, issuer: str, iat: int, reference: str, **fields: Any) -> str:
    """A signed AP2 receipt. Pass `error` and `error_description` for a rejection."""
    status = "Error" if "error" in fields else "Success"
    return jws_sign(jcs({"status": status, "iss": issuer, "iat": iat, "reference": reference, **fields}), key)
