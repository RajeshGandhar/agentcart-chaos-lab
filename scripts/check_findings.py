"""Reproduce the findings in findings/ from the pinned official sources. Writes results/findings.json."""

from __future__ import annotations

import json
import re
import sys
import time

from common import fetch, save

from agentcart.crypto import make_key, sign_message, verify_message
from agentcart.versions import AP2_COMMIT, AP2_REPO, UCP_COMMIT, UCP_REPO

ap2 = fetch(AP2_REPO, AP2_COMMIT, "ap2")
ucp = fetch(UCP_REPO, UCP_COMMIT, "ucp")
sys.path.insert(0, str(ap2 / "code" / "sdk" / "python"))


def schema(path: str) -> dict:
    return json.loads((ucp / "source" / "schemas" / path).read_text(encoding="utf-8"))


def sdk_mandate() -> str:
    """A delegated checkout mandate made by the official AP2 SDK alone."""
    from ap2.sdk.generated.checkout_mandate import CheckoutMandate
    from ap2.sdk.generated.open_checkout_mandate import LineItemRequirements, LineItems, OpenCheckoutMandate
    from ap2.sdk.mandate import MandateClient
    from jwcrypto.jwk import JWK

    user_key, agent_key = (JWK.generate(kty="EC", crv="P-256") for _ in range(2))
    now = int(time.time())
    want = LineItemRequirements(id="w1", acceptable_items=[{"id": "rose", "title": "Rose"}], quantity=1)
    items = LineItems(type="checkout.line_items", items=[want])
    opened = OpenCheckoutMandate(constraints=[items], cnf={"jwk": json.loads(agent_key.export_public())}, iat=now, exp=now + 600)
    client = MandateClient()
    root = client.create([opened], user_key)
    closed = CheckoutMandate(checkout_jwt="a.b.c", checkout_hash="h", iat=now, exp=now + 600)
    return client.present(agent_key, root, [closed], nonce="n", aud="shop")


def main() -> int:
    token = sdk_mandate()
    pattern = schema("common/payment_ap2_mandate.json")["$defs"]["checkout_mandate"]["pattern"]
    extension = schema("common/payment_ap2_mandate.json")
    receipt = json.loads((ap2 / "code/sdk/schemas/ap2/payment_receipt.json").read_text(encoding="utf-8"))

    # One signed reply, checked twice: nothing in it says which request it answers.
    key = make_key("shop")
    reply = sign_message({"status": 200, "headers": {}, "body": b'{"status":"declined"}'}, key, 1_800_000_000)
    signer, _ = verify_message(reply, {"shop": key.jwk})
    covered = reply["headers"]["signature-input"].split(")")[0].removeprefix("sig1=(")

    result = {
        "ucp_commit": UCP_COMMIT,
        "ap2_commit": AP2_COMMIT,
        "checkout_mandate_pattern": pattern,
        "sdk_mandate_shape": re.sub(r"[A-Za-z0-9_-]+", "x", token),
        "pattern_accepts_sdk_mandate": bool(re.fullmatch(pattern, token)),
        "ucp_extension_mentions_receipt": "receipt" in json.dumps(extension).lower(),
        "ucp_checkout_has_merchant": "merchant" in schema("shopping/checkout.json")["properties"],
        "ap2_payment_receipt_fields": sorted(receipt["properties"]),
        "ap2_schemas_about_refunds": sorted(p.name for p in (ap2 / "code/sdk/schemas/ap2").rglob("*.json") if "refund" in p.name),
        "reply_signature_covers": covered,
        "reply_signature_valid_without_its_request": signer == "shop",
    }
    save("findings.json", result)
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
