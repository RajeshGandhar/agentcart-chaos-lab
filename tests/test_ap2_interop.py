"""The official AP2 SDK must accept our mandates and reject broken ones. Needs the pinned SDK in .cache/ap2."""

import json
import sys

import pytest
from common import CACHE

from agentcart.crypto import jws_payload, make_key, sha256_b64u
from agentcart.faults import Buy, Event, Schedule
from agentcart.sim import run

SDK = CACHE / "ap2" / "code" / "sdk" / "python"
pytestmark = pytest.mark.skipif(not SDK.exists(), reason="run scripts/fetch_ap2.py first")


@pytest.fixture(scope="module")
def sdk():
    sys.path.insert(0, str(SDK))
    from ap2.sdk import checkout_mandate_chain, mandate, payment_mandate_chain
    from jwcrypto.jwk import JWK

    user = JWK.from_json(json.dumps(make_key("user").jwk))
    client = mandate.MandateClient()

    def verify(token: str, aud: str, nonce: str, now: int):
        return client.verify(token, lambda _: user, expected_aud=aud, expected_nonce=nonce, current_time=now)

    return verify, checkout_mandate_chain.CheckoutMandateChain, payment_mandate_chain.PaymentMandateChain


@pytest.fixture(scope="module")
def signed():
    """The complete request of one clean purchase."""
    world = run(Schedule((Buy("p1", quantity=2),)))
    wire = next(m.wire for _, m in world.agent.journal if m.wire.get("path", "").endswith("/complete"))
    body = json.loads(wire["body"])
    return body["ap2"]["checkout_mandate"], body["payment"]["instruments"][0]["credential"]["token"]


def outer(token: str) -> dict:
    return jws_payload(token.split("~~")[1].split("~")[0])


def test_sdk_accepts_our_checkout_mandate(sdk, signed):
    verify, CheckoutChain, _ = sdk
    head = outer(signed[0])
    chain = CheckoutChain.parse(verify(signed[0], head["aud"], head["nonce"], head["iat"]))
    jwt = chain.closed_mandate.checkout_jwt
    assert chain.verify(expected_checkout_hash=sha256_b64u(jwt), checkout_jwt=jwt) == []


def test_sdk_accepts_our_payment_mandate(sdk, signed):
    verify, _, PaymentChain = sdk
    head = outer(signed[1])
    chain = PaymentChain.parse(verify(signed[1], head["aud"], head["nonce"], head["iat"]))
    assert chain.verify(expected_transaction_id=chain.closed_mandate.transaction_id) == []


def test_sdk_rejects_a_changed_mandate(sdk, signed):
    verify, _, _ = sdk
    head = outer(signed[1])
    first, second = signed[1].split("~~")
    broken = f"{first}~~{second[:200]}{'A' if second[200] != 'A' else 'B'}{second[201:]}"
    with pytest.raises(Exception):  # noqa: B017 - the SDK raises several types
        verify(broken, head["aud"], head["nonce"], head["iat"])


def test_sdk_rejects_an_expired_mandate(sdk, signed):
    verify, _, _ = sdk
    head = outer(signed[1])
    with pytest.raises(Exception):  # noqa: B017
        verify(signed[1], head["aud"], head["nonce"], head["iat"] + 100_000)


def test_our_receipts_fit_the_ap2_schemas(sdk):
    from ap2.sdk.generated.checkout_receipt import CheckoutReceipt
    from ap2.sdk.generated.payment_receipt import PaymentReceipt

    paid = run(Schedule((Buy("p1"),)))
    refused = run(Schedule((Buy("p1"),), (Event("short_mandate", "p1", 1), Event("skew", "psp", 120))))
    seen = set()
    for world in (paid, refused):
        for _, message in world.agent.journal:
            extra = json.loads(message.wire["body"] or b"{}").get("ap2", {})
            for name, model in (("checkout_receipt", CheckoutReceipt), ("payment_receipt", PaymentReceipt)):
                if name in extra:
                    payload = jws_payload(extra[name])
                    model.model_validate(payload)
                    seen.add((name, payload["status"]))
    assert {("checkout_receipt", "Success"), ("checkout_receipt", "Error"), ("payment_receipt", "Success")} <= seen
