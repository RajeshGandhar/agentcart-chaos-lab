# AgentCart Chaos Lab: break AI shopping before customers do

## Problem
Shops are starting to sell to AI agents through open protocols such as UCP and AP2. The standard tests check message shapes. They do not show what happens to the money when a price changes mid-checkout, a reply is lost, or a product page tries to talk the agent into buying more.

## Prior work to read first
- Universal-Commerce-Protocol/conformance and vishkaty/ucp-conformance
- The AP2 specification (google-agentic-commerce/AP2)
- EauDoon/mandatebound and ap2-evidence-pack: evidence for disputes
- The storefront survey at aiscan.site: adoption is still early, and AP2 support was not found on live shops. State this plainly in the README.

## Build
1. A reference shop, a payment provider with test money, and a buyer agent, each its own process, using the current published versions of the protocols. Pin and record the versions.
2. A chaos layer between them: lost replies, repeats, reordering, delays, clock skew, price or stock change after quote, expired mandates, partial shipping, currency rounding.
3. A hostile shop: hidden instructions in descriptions and reviews, a swapped item, a changed total, a fake "price drop" that needs a bigger purchase.
4. Money rules checked after every run: never charged more than the mandate, never charged twice, no order without payment, no payment without an order or refund, every charge explained by a signed record.
5. A seeded explorer that searches fault combinations and shrinks a failure to the shortest story.
6. For each failure, a one-page timeline that says which party broke which rule, using the signed records only.
7. An adapter so that any shop with a test endpoint can be checked. Only run it against local copies.

## Hard parts
Protocol drafts are moving. Faults that combine. Deciding who is at fault from evidence rather than from the simulator's hidden truth.

## Acceptance checks
1. With no faults, 1,000 purchases complete and break no money rule.
2. Fifteen planted bugs in the shop, payment or agent are each found and shrunk to 8 events or fewer.
3. The same seed replays the same failure 20 times out of 20.
4. The fault verdict agrees with the known truth in at least 95% of 300 generated disputes; list every miss.
5. The reference shop passes the official conformance suite at the pinned version, or each gap is listed.
6. At least 50,000 fault schedules are explored in the full run; the fast check runs 1,000.
