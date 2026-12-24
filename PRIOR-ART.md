# Prior art

Read on 2026-12-24. Repository facts come from clones at the commits named here or from README pages;
paper facts come from the arXiv pages. Where only a README or an abstract was read, that is said.

## The projects named in the brief

| Project | What it does well | What it leaves open |
| --- | --- | --- |
| [Universal-Commerce-Protocol/conformance](https://github.com/Universal-Commerce-Protocol/conformance) at `c30531e` | The official suite. Runs against any live UCP shop, skips what the shop does not advertise, ties tests to numbered spec rules. | Checks one shop's responses, one request at a time. It has replay tests for idempotency keys, but no lost replies, no payment provider and no money ledger. Its one positive AP2 test is skipped, because the suite has no signed mandate to send. |
| [vishkaty/ucp-conformance](https://github.com/vishkaty/ucp-conformance) (`spck-conformance`) at `b9de3f7` | Independent checker for shops, plus an "agent lane" that grades the buyer agent. Every check is proved able to fail by injecting the defect it looks for. | Defects are injected one at a time into messages. No fault schedules, no shrinking, no ledger, no decision on who is to blame between three parties. |
| [AP2 v0.2.0](https://github.com/google-agentic-commerce/AP2) at `e1ea56d` | Defines signed mandates and receipts, and which of them serve as dispute evidence. | Says that using the evidence to resolve a dispute is outside its scope. |
| [EauDoon/mandatebound](https://github.com/EauDoon/mandatebound) at `8aa028b` | Seals, verifies and replays UCP/AP2 evidence offline, and names what is missing or altered. | Assesses a case it is given. It does not generate failures, and it deliberately does not rule on liability. |
| `EauDoon/ap2-evidence-pack` | The URL returns 404. The "Evidence Pack" feature is now part of MandateBound v1.2. | Same as above. |

## Adoption: still early

The aiscan.site article [Agentic commerce protocols explained](https://aiscan.site/blog/agentic-commerce-protocols-explained)
(8 Sept 2026, updated 24 Dec 2026) probed 30 well-known stores: 21 served a valid UCP profile, and 0 of those 21
declared an AP2 payment handler. The sample was chosen by hand. Other counts agree that AP2 is almost absent:
[one store](https://dev.to/benjifisher/the-state-of-agentic-commerce-may-2026-500g) among 5,294 in a May 2026 directory, and
[4 of 115,468 domains](https://technologychecker.io/blog/agentic-commerce-statistics-insights) in a November 2026 scan.
So this project tests a protocol combination that live shops have hardly begun to use.

## Newer and adjacent work found by search

| Work | Overlap | Difference |
| --- | --- | --- |
| [paylane](https://github.com/muin-s/paylane) (README read) | Seeded fault injection against a payments core, with money invariants including no double charge. | One payment service. No UCP/AP2, no shrinking, no fault attribution. |
| [no-double-charge](https://github.com/truthislam/no-double-charge) (README read) | Seeded chaos over 300 orders; safety rules removed one by one to prove the test bites. | One checkout. No protocol, shrinking or attribution. |
| [CASCADE](https://github.com/g4stein/cascade) (README read) | Virtual-time replay of a double charge, with a comparison of repair policies. | One failure family, no protocol, no attribution. |
| [double-charge-bench](https://github.com/digbijoylabs/double-charge-bench) (README read) | 23 fixed payment and retry scenarios for LLM agents. | Grades the model's action, not a three-party system. |
| [LIMBO, arXiv 2609.29095](https://arxiv.org/abs/2609.29095) (abstract read) | Twelve fault modes, graded against a ledger of committed effects, 25,930 episodes. | Measures models on generic services. Not UCP/AP2, no blame from signed records. |
| [Breaking a refund tool with AWS FIS](https://builder.aws.com/content/3M1GyhJPiZgga8hux0hW4t5PVBS/i-broke-my-agents-refund-tool-with-aws-fis-it-refunded-one-order-three-times) | Lost acknowledgements cause triple refunds. | A demonstration on one tool. |
| [ReliabilityBench, arXiv 2601.06112](https://arxiv.org/abs/2601.06112) | Injects timeouts and partial replies into agents' tools. | Checks task success, not money. |
| [Whispers of Wealth, arXiv 2601.22569](https://arxiv.org/abs/2601.22569) and [Beyond the Mandate, arXiv 2608.23858](https://arxiv.org/abs/2608.23858) | Prompt injection and a threat model for AP2. | Attacks only. No network faults or shrinking. |
| [When the Price Matches but the Order Changes, arXiv 2612.05226](https://arxiv.org/abs/2612.05226) | Swapped merchants and orders that keep the price. | Tests the buyer's approval step only. |

Open proposals in the two protocols point the same way: signed receipts for every charge and refund
([ucp#1063](https://github.com/Universal-Commerce-Protocol/ucp/issues/1063)), a defined checkout JWT
([ucp#905](https://github.com/Universal-Commerce-Protocol/ucp/issues/905)), consuming a mandate once
([AP2#346](https://github.com/google-agentic-commerce/AP2/issues/346)). They change the protocols; this project measures what
goes wrong with the published ones. See [findings/](findings/README.md).

Deterministic simulation, property-based testing and delta debugging are old, well-understood ideas. Nothing here
claims to have invented them.

## Has someone already done the main idea?

In part. **Seeded faults plus a no-double-charge check already exists** (paylane, no-double-charge), and
**verifying AP2 dispute evidence already exists** (MandateBound). We found no project that joins the two for UCP and AP2.
The search was a few hours on public pages, so this means "not found", not "does not exist".

The project therefore concentrates on the open gap between them:

1. fault schedules across **three signing parties** (shop, payment provider, agent) on the published UCP and AP2 formats;
2. shrinking a money failure to its shortest story;
3. **naming the party that broke a rule from signed records alone**, and measuring how often that is right
   against a truth the judge never sees.
