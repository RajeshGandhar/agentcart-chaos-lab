# Findings in other projects

Seen while building against UCP `v2026-08-25` and AP2 `v0.2.0`. `python scripts/check_findings.py` reproduces the first
four from the pinned official sources and writes `results/findings.json`.

**None of these is new.** On 2026-12-24 a search of the two issue trackers showed each one already reported. They are kept here
because this project has to work around them. Nothing was sent to anyone.

| # | What we saw | Already reported as | What this project does |
| --- | --- | --- | --- |
| 1 | The pattern for `ap2.checkout_mandate` in UCP's schema rejects a delegated mandate made by the official AP2 SDK: it allows neither the final `~` nor the `~~` between two mandates. | [ucp#599](https://github.com/Universal-Commerce-Protocol/ucp/issues/599), [ucp#496](https://github.com/Universal-Commerce-Protocol/ucp/pull/496) | Sends the form the AP2 SDK uses. |
| 2 | UCP signs a reply over its status, body digest and content type. Nothing in the signature says which request it answers, so a signed "declined" could be shown as the answer to another request. | [ucp#698](https://github.com/Universal-Commerce-Protocol/ucp/issues/698) | The provider puts the request's idempotency key inside the signed body. |
| 3 | An AP2 payment receipt has no field for the amount, and AP2 has no refund receipt. Alone, a receipt cannot explain a charge. | [AP2#424](https://github.com/google-agentic-commerce/AP2/issues/424), [ucp#1063](https://github.com/Universal-Commerce-Protocol/ucp/issues/1063) | The provider adds `amount` and `currency` and signs its own refund receipt. |
| 4 | AP2's "allowed merchants" limit reads `merchant` from the checkout. UCP's checkout schema does not define that field, so the AP2 SDK reports `Missing merchant in checkout` for a plain UCP checkout. | Known to AP2: its schema calls the field "an AP2 extension". No UCP issue found. | The shop adds `merchant` before it signs. |
| 5 | The AP2 specification hashes the whole closed mandate for a receipt's `reference`. The SDK samples hash only its first part. | [AP2#405](https://github.com/google-agentic-commerce/AP2/issues/405) | Follows the specification text. |
| 6 | No AP2 verifier has to remember that a payment mandate was already used. | [AP2#346](https://github.com/google-agentic-commerce/AP2/issues/346) | Off by default, as in the specification. Its effect is measured in `results/single_use.json`. |

The adapter found no broken money rule in the official UCP sample shop (`results/adapter.json`). It cannot see that shop's
provider, which is a mock inside the shop, so this says only that the replies and orders were consistent.
