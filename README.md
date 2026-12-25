# AgentCart Chaos Lab

Shops are starting to sell to AI agents through open protocols (UCP for the checkout, AP2 for permission to pay), and the standard tests check the shape of
their messages. They do not show what happens to the buyer's money when a reply is lost, a price changes mid-checkout, or a product page tells the agent to buy more.

**Main result: of seven money bugs planted in a shop, the official UCP conformance suite noticed 1. This lab found all 7** and shrank each one to a story of 4 steps or fewer.

![Seven planted shop bugs: the official suite found one, this lab found seven](results/suite_vs_lab.png)

The suite does not claim to test this. It runs without lost replies or short deliveries, and several of these bugs only wake up when those happen. So the chart shows a gap between two kinds of test, not a fault in the suite.

## In plain words

**Who it is for**

- Developers who are adding agent checkout (UCP) or agent payments (AP2) to a shop.
- Payment and platform teams who need to know who is at fault when an agent's order goes wrong.
- People building shopping agents, who want to see how an agent behaves when a shop is slow, wrong or hostile.

**Why it is useful.** A shop can pass every format test and still charge a buyer twice when one message arrives late. This lab causes that kind of trouble on purpose, with test money, and shows the shortest story that leads to it.

**How to use it**

1. **Look:** download the repository and open a page in `results/timelines/` to see how a failure is explained.
2. **Find a bug yourself:** run the `find` command in the quick start. It searches, shrinks the story and names who broke the rule.
3. **Check your own shop:** run a local copy of it and point the lab at it, as described under [Check another shop](#check-another-shop).

## What it does

1. Runs a shop, a payment provider with test money and a buyer's agent. Each can be its own HTTP process. They speak UCP `2026-08-25` and AP2 `v0.2.0`.
2. Breaks things between them: lost, repeated, late and reordered messages, wrong clocks, price and stock changes, expiring mandates, short deliveries, currency rounding, cancels, and a hostile shop.
3. Checks five money rules after every run: never more than the mandate, never twice, no order without payment, no payment without an order or refund, and a signed record for every charge.
4. Searches fault combinations from a seed and shrinks any failure to its shortest story.
5. Writes one page per failure that names **who broke which rule, from signed records only** ([example](results/timelines/shop_new_key_on_retry.html)).

## Quick start

Needs Python 3.12 or newer. On Windows, use `.venv\Scripts\python` in place of `.venv/bin/python`.

```
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m agentcart find shop_new_key_on_retry
```

The last command searches, shrinks and prints the story:

```
Found at schedule 3, shrunk from 7 events to 2:
   buy p2 tulip 1 100  0
   delay p2:charge:1:q 12000

VERDICT
  Shop broke the rule: The buyer is never charged twice for one request.
    Sent 2 charge requests with different keys for one mandate.
```

Then try:

```
.venv/bin/python -m agentcart bugs            # the fifteen planted bugs
.venv/bin/python -m agentcart explore         # 1,000 random schedules against the reference system
.venv/bin/python verify.py --fast             # the acceptance checks without the network
.venv/bin/python verify.py                    # all of them; needs git and the network
```

## Measured

`python verify.py` runs the six checks and rewrites these files.

| Check | Measured | File |
| --- | --- | --- |
| Purchases with no fault | 1000 of 1000 completed, 0 rules broken; 100 of 100 through the HTTP processes | [clean_purchases.json](results/clean_purchases.json) |
| Planted bugs found | 15 of 15, longest shrunk story 4 events | [planted_bugs.json](results/planted_bugs.json) |
| Same seed, same failure | 20 of 20 identical | [replay.json](results/replay.json) |
| Fault verdict against the hidden truth | 298 of 300 disputes (99.33%); 0 of 100 faultless runs blamed on someone | [verdicts.json](results/verdicts.json) |
| Official conformance suite | 88 passed, 0 failed, 84 not run, each with its reason | [conformance.json](results/conformance.json) |
| Fault schedules explored | 51886 different ones, 0 broke a rule in the reference system | [exploration.json](results/exploration.json) |

**Other seeds.** A reviewing session looked for the fifteen planted bugs again with 5 seeds that are used nowhere else in this repository: 75 of 75 searches found their bug, the longest shrunk story has 4 events,
and 0 of 3000 more schedules broke a rule in the reference system ([other_seeds.json](results/other_seeds.json)).

**Do not read 99.33% as "the judge is almost always right".** Those disputes come from the fifteen bugs the judge was developed against, with a new seed. On kinds of
misbehaviour it had never met, its first scores were **85.7%** ([280 disputes](results/judge/round1-frozen-judge.json)) and **70.0%**
([200 disputes](results/judge/round2-first-try.json)). One kind it still misses every time: a shop that confirms two orders for one payment (0 of 40 in
[the latest score](results/judge/round2-final-judge.json)).

## Check another shop

```
.venv/bin/python -m agentcart.adapter target.json
```

`target.json` holds `name`, `url`, `item`, `good_card` and `bad_card` (UCP payment instruments the shop accepts and declines in test mode), and optionally `ledger_url`.
It refuses any address that is not on this machine: run a local copy. On a local copy of the official UCP sample shop it played 60 stories, 43 of which ended in an order, and found no broken rule
([adapter.json](results/adapter.json)). [scripts/check_local_shops.py](scripts/check_local_shops.py) shows how.

## Limits

- **Adoption is early.** The [aiscan.site survey](https://aiscan.site/blog/agentic-commerce-protocols-explained) looked at 30 well-known stores: 21 had a valid UCP profile and
  **none of them declared AP2**. This lab tests a combination that live shops have hardly begun to use, and it has only been run on local shops.
- The shop, the provider and the agent were all written for this project. The planted bugs are realistic, but they are not taken from real incidents.
- Of 52,000 schedules, 46826 aim a fault at a certain message. In 39217 at least one of those messages came, and in 16427 all of them did.
- The judge trusts the provider's bank statement. It cannot prove that a parcel was sent. When records are missing it can name an innocent party too: that happened in one of the two misses above. The other was a careless shop that left no trace.
- The page names who broke a technical rule. It is not a legal finding.
- The shop offers no cart, account linking, payment terms, product lookup or MCP transport, so the suite skips those tests.
- The optional test with a real Claude model was **not run** ([model_eval.json](results/model_eval.json)): no API key was set. Its code is tested on scripted replies.
- The protocols are moving. Every version and commit is pinned in [versions.py](agentcart/versions.py). Known problems we had to work around are in [findings/](findings/README.md).

## Related work

- [UCP conformance suite](https://github.com/Universal-Commerce-Protocol/conformance) and [vishkaty/ucp-conformance](https://github.com/vishkaty/ucp-conformance): do the messages of a shop follow the specification?
- [AP2](https://github.com/google-agentic-commerce/AP2): defines the signed mandates and receipts, and leaves deciding a dispute out of scope.
- [EauDoon/mandatebound](https://github.com/EauDoon/mandatebound): seals and checks UCP/AP2 evidence for a dispute you already have.
- [paylane](https://github.com/muin-s/paylane) and [no-double-charge](https://github.com/truthislam/no-double-charge): seeded faults and a no-double-charge rule for one payment service.

Seeded faults for payments exist, and so does checking AP2 evidence. We found nothing that joins them for UCP and AP2; that is the gap this project works on. See [PRIOR-ART.md](PRIOR-ART.md).

## How it was built and checked

Built with [Claude Code](https://claude.com/claude-code), working alone from [SPEC.md](SPEC.md). No person has reviewed the code yet. It was checked by the six checks above, by a second Claude agent that reviewed it against the brief and found nine problems, all fixed,
by unit tests, by the official AP2 SDK reading our mandates and receipts, by running the same stories in the simulator and in real processes, and by a test that compares the numbers on
this page with the files in `results/`. A second Claude Code session reviewed it on 2026-12-25, with seeds of its own and on Linux. [REPORT.md](REPORT.md) lists what failed on the way. [DECISIONS.md](DECISIONS.md) gives the reasons for each choice.

MIT licence.
