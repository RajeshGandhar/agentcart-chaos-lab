"""The evidence file of a dispute: signed messages, a signed bank statement and public keys.

Everything here is plain JSON. It carries no fault schedule, no bug names, no message labels
and nothing about which messages were lost.
"""

from __future__ import annotations

import json
import random


def collect(world) -> dict:  # noqa: ANN001 - a sim.World or net.Lab
    records = []
    for holder, party in world.parties.items():
        for number, (direction, message) in enumerate(party.journal):
            wire = message.wire
            records.append(
                {
                    "holder": holder,
                    "number": number,
                    "direction": direction,
                    "message": {**wire, "headers": dict(wire["headers"]), "body": wire["body"].decode()},
                }
            )
    return {"statement": world.psp.statement(), "records": records, "keys": world.psp.jwks}


def damage(evidence: dict, mode: str, culprit: str | None, rng: random.Random) -> dict:
    """Return a copy as it might reach a judge in real life.

    `withheld`: the party at fault hands over nothing. `forged`: it hands over its records
    with the amounts changed. `gaps`: every record is missing with probability 10%.
    """
    records = json.loads(json.dumps(evidence["records"]))
    if mode == "withheld":
        records = [r for r in records if r["holder"] != culprit]
    elif mode == "gaps":
        records = [r for r in records if rng.random() >= 0.10]
    elif mode == "forged":
        for record in records:
            if record["holder"] == culprit:
                record["message"]["body"] = record["message"]["body"].replace('"amount":', '"amount":1')
    return {**evidence, "records": records}
