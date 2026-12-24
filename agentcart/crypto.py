"""Keys, canonical JSON, JWS and RFC 9421 message signatures (ES256 only)."""

from __future__ import annotations

import base64
import hashlib
import json
from functools import lru_cache
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)

_P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


class SignatureError(ValueError):
    """A signature, or the structure around it, does not verify."""


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sha256_b64u(text: str | bytes) -> str:
    return b64u(hashlib.sha256(text.encode() if isinstance(text, str) else text).digest())


def jcs(value: Any) -> bytes:
    """RFC 8785 canonical JSON, for the subset used here.

    Money is integer minor units, so floats never appear; they are refused rather than
    serialised in a way another implementation might not reproduce.
    """
    _refuse_non_jcs(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _refuse_non_jcs(value: Any) -> None:
    if isinstance(value, float):
        raise TypeError("floats are not allowed in signed JSON")
    if isinstance(value, dict):
        for key, member in value.items():
            if not key.isascii():
                raise TypeError("non-ASCII object keys are not supported")
            _refuse_non_jcs(member)
    elif isinstance(value, list):
        for member in value:
            _refuse_non_jcs(member)


class Key:
    """An ES256 signing key derived from a label, so that test worlds are reproducible."""

    def __init__(self, label: str, *, deterministic: bool = True) -> None:
        digest = hashlib.sha256(b"agentcart-test-key:" + label.encode()).digest()
        self._private = ec.derive_private_key(
            int.from_bytes(digest, "big") % (_P256_ORDER - 1) + 1, ec.SECP256R1()
        )
        numbers = self._private.public_key().public_numbers()
        self.kid = label
        self.jwk = {
            "kid": label,
            "kty": "EC",
            "crv": "P-256",
            "x": b64u(numbers.x.to_bytes(32, "big")),
            "y": b64u(numbers.y.to_bytes(32, "big")),
            "use": "sig",
            "alg": "ES256",
        }
        # RFC 6979 nonces make a replay byte-identical. The separate processes use random
        # nonces, as AP2 asks for checkout signatures.
        self._algorithm = ec.ECDSA(hashes.SHA256(), deterministic_signing=deterministic)

    def sign(self, data: bytes) -> bytes:
        r, s = decode_dss_signature(self._private.sign(data, self._algorithm))
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")


@lru_cache(maxsize=256)
def make_key(label: str, deterministic: bool = True) -> Key:
    return Key(label, deterministic=deterministic)


@lru_cache(maxsize=256)
def _public(x: str, y: str) -> ec.EllipticCurvePublicKey:
    return ec.EllipticCurvePublicNumbers(
        int.from_bytes(unb64u(x), "big"), int.from_bytes(unb64u(y), "big"), ec.SECP256R1()
    ).public_key()


@lru_cache(maxsize=4096)
def _verify(x: str, y: str, data: bytes, signature: bytes) -> bool:
    if len(signature) != 64:
        return False
    der = encode_dss_signature(
        int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
    )
    try:
        _public(x, y).verify(der, data, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return False
    return True


def check(jwk: dict[str, str], data: bytes, signature: bytes) -> bool:
    return _verify(jwk["x"], jwk["y"], data, signature)


# --- JWS -------------------------------------------------------------------------------


def jws_sign(payload: bytes, key: Key, **header: Any) -> str:
    head = b64u(jcs({"alg": "ES256", "kid": key.kid, **header}))
    signing_input = f"{head}.{b64u(payload)}"
    return f"{signing_input}.{b64u(key.sign(signing_input.encode()))}"


def jws_verify(token: str, jwk: dict[str, str]) -> tuple[dict, dict]:
    """Return (header, payload), or raise SignatureError."""
    try:
        head, body, signature = token.split(".")
        header, payload = json.loads(unb64u(head)), json.loads(unb64u(body))
        raw = unb64u(signature)
    except (ValueError, TypeError) as error:
        raise SignatureError(f"malformed JWS: {error}") from error
    if header.get("alg") != "ES256":
        raise SignatureError("unsupported alg")
    if not check(jwk, f"{head}.{body}".encode(), raw):
        raise SignatureError("bad signature")
    return header, payload


def jws_payload(token: str) -> dict:
    """Decode a JWS payload without checking its signature."""
    return json.loads(unb64u(token.split(".")[1]))


# --- RFC 9421 HTTP message signatures, with the components UCP requires ----------------

_REQUEST_COMPONENTS = (
    "@method", "@authority", "@path", "ucp-agent", "idempotency-key", "webhook-id", "webhook-timestamp",
    "content-digest", "content-type",
)  # fmt: skip
_RESPONSE_COMPONENTS = ("@status", "content-digest", "content-type")


def content_digest(body: bytes) -> str:
    return f"sha-256=:{base64.b64encode(hashlib.sha256(body).digest()).decode()}:"


def _signature_base(message: dict, components: list[str], params: str) -> bytes:
    derived = {
        "@method": message.get("method"),
        "@authority": message.get("authority"),
        "@path": message.get("path"),
        "@status": str(message.get("status")),
    }
    lines = []
    for name in components:
        value = derived[name] if name.startswith("@") else message["headers"][name]
        lines.append(f'"{name}": {value}')
    lines.append(f'"@signature-params": {params}')
    return "\n".join(lines).encode()


def sign_message(message: dict, key: Key, created: int) -> dict:
    """Sign a request or response dict in place: {method, authority, path | status, headers, body}."""
    headers = message["headers"]
    if message["body"]:
        headers["content-digest"] = content_digest(message["body"])
        headers["content-type"] = "application/json"
    wanted = _RESPONSE_COMPONENTS if "status" in message else _REQUEST_COMPONENTS
    components = [c for c in wanted if c.startswith("@") or c in headers]
    listed = " ".join(f'"{c}"' for c in components)
    params = f'({listed});created={created};keyid="{key.kid}"'
    headers["signature-input"] = f"sig1={params}"
    raw = key.sign(_signature_base(message, components, params))
    headers["signature"] = f"sig1=:{base64.b64encode(raw).decode()}:"
    return message


def verify_message(message: dict, jwks: dict[str, dict]) -> tuple[str, int]:
    """Return (key id, created), or raise SignatureError."""
    headers = message["headers"]
    try:
        params = headers["signature-input"].removeprefix("sig1=")
        raw = base64.b64decode(headers["signature"].removeprefix("sig1=:").rstrip(":"))
        listed, _, rest = params[1:].partition(")")
        components = [part.strip('"') for part in listed.split()]
        fields = dict(part.split("=", 1) for part in rest.strip(";").split(";"))
        kid, created = fields["keyid"].strip('"'), int(fields["created"])
        jwk = jwks[kid]
        required = {"@status"} if "status" in message else {"@method", "@authority", "@path"}
        if "idempotency-key" in headers and "status" not in message:
            required.add("idempotency-key")
        if message["body"]:
            required.add("content-digest")
            if headers["content-digest"] != content_digest(message["body"]):
                raise SignatureError("content-digest does not match the body")
        if not required <= set(components):
            raise SignatureError("signature does not cover the required components")
        base = _signature_base(message, components, params)
    except (KeyError, ValueError, IndexError) as error:
        raise SignatureError(f"missing or malformed signature: {error!r}") from error
    if not check(jwk, base, raw):
        raise SignatureError("bad signature")
    return kid, created
