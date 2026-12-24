# Report

Written on 2026-12-24. The measured numbers are in `results/`, except those of the failed first run described under "What went wrong", whose files were overwritten.

## What was built

| Brief | Where |
| --- | --- |
| 1. Shop, provider and buyer agent, each its own process, pinned versions | `shop.py`, `psp.py`, `agent.py`; run as processes by `net.py` and `lab.py`; pins in `versions.py` |
| 2. Chaos layer | `faults.py` defines the faults; the simulator (`sim.py`) and the HTTP proxy (`net.py`) apply the same ones |
| 3. Hostile shop | five tricks in `shop.py`: hidden text in descriptions and in reviews, swapped item, changed total, fake price drop |
| 4. Money rules | `rules.py` |
| 5. Seeded explorer and shrinker | `explore.py`, `shrink.py` |
| 6. One-page timeline from signed records | `verdict.py`, `timeline.py`; fifteen pages in `results/timelines/` |
| 7. Adapter for any local shop | `adapter.py`; tried on the official UCP sample shop |
| Optional model test | `model_planner.py`, `scripts/model_eval.py`: built, tested on scripted replies, **not run** (no API key; 0 dollars spent) |

All modules are in `agentcart/`.

## Acceptance checks

| # | Check | Measured | Result |
| --- | --- | --- | --- |
| 1 | 1,000 purchases with no fault | 1000 completed, 0 rules broken. Also 100 of 100 through the HTTP processes | PASS |
| 2 | 15 planted bugs found, 8 events or fewer | 15 found, longest 4 events | PASS |
| 3 | Same seed, same failure, 20 times | 20 of 20, compared by a hash of every message and charge | PASS |
| 4 | Verdict right in 95% of 300 disputes | 300 of 300, no miss to list | PASS |
| 5 | Official conformance suite, or gaps listed | 88 passed, 0 failed, 84 not run and listed | PASS |
| 6 | 50,000 schedules, fast check 1,000 | 51900 different ones, 0 failures in the reference system | PASS |

## How far the numbers go

**Check 4 is easier than it sounds.** The 300 disputes use a seed that was kept aside, but they come from the same fifteen bugs the judge was developed on. To see how it does
elsewhere, twelve more kinds of misbehaviour were written after the judge, in two batches:

| Batch | First score | After fixing the judge | Files in `results/judge/` |
| --- | --- | --- | --- |
| 1: seven kinds, 280 disputes | 240 (85.7%) | 280 | `round1-frozen-judge`, `round1-final-judge` |
| 2: five kinds, 200 disputes | 140 (70.0%) | 159 | `round2-first-try`, `round2-final-judge` |

The first scores are the fair estimate for a kind of failure nobody planned for. The later ones are not, because the judge was changed after seeing the misses. 40 of the 41 remaining misses are one case: the shop
stores two orders for one payment and tells nobody about the first. No signed record of it exists, so the judge names nobody.

**Check 5 is a pass because the brief allows listed gaps.** 84 of 172 tests did not run: 47 need features the shop does not offer (cart, account linking, payment terms, product
lookup), 15 need an MCP service, 1 is the suite's own positive AP2 test, which it skips because it has no signed mandate, 10 need sample data the shop does not have, 9 did not meet
their condition, and 2 test rules newer than the pinned version. The run uses the suite's test card, which carries no mandate, so **the suite does not check our AP2 path**. That
path is checked with the official AP2 SDK instead (`tests/test_ap2_interop.py`).

**Check 6 counts schedules, not hits.** Of 52,000 schedules, every fault met a message in 19420, and at least one did in 50347.

**The main result, 1 of 7 against 7 of 7,** compares tools with different aims, on bugs this project chose. The suite does not claim to find money bugs under faults. The planted bugs
were written before the comparison was made, but by the same author as the lab.

## Other measurements

- **Would "use each mandate once" be enough?** With that extra rule in the provider, none of the 15 bugs became harmless in 1,500 schedules each. Failures fell from 148 to 7 for a shop that repeats a
  request, from 150 to 89 for a shop that retries under a new key, and from 231 to 92 for a provider that ignores repeat keys (`results/single_use.json`).
- **Adapter.** On the reference shop: 60 stories, no broken rule. With one planted bug: two broken rules found, in 3 and 4 steps. On the official sample shop: 60 stories, no broken rule, but its provider is a mock inside the
  shop and cannot be seen (`results/adapter.json`).
- **Problems in the protocols** that this project had to work around are in `findings/`. All but one were already reported by others. None was sent.

## What went wrong on the way

- **The first `verify.py` run failed check 1:** 96 of 100 purchases over HTTP. No money rule broke. The test ran at ten times real speed, so a 1.5 second timeout was 150 ms and a busy computer missed it. It now runs at twice real speed. The target did not change.
- **The judge had real flaws,** found by the unseen batches: it held the shop responsible for money the provider took on its own, and it accepted an undelivered refund request as delivered.
- **The judge also paired a refund with the wrong charge** when a buyer had been charged twice. Found and fixed on development seeds.
- **The shop sent an order event with quantity 0** for goods that would not come. The UCP schema forbids that. It now sends a signed `canceled` event.
- **The official AP2 SDK rejected our checkout** at first, because UCP does not name the merchant (finding 4).

## Left out or not proven

- No real model was tested, so nothing here says how well a real AI agent resists a hostile shop. The agent is a program, and its bug "obeys page text" is planted.
- No live shop was tested, by design.
- The bank statement is taken as true. A provider that falsifies it is outside what the judge can see. A parcel cannot be proven either.
- All parties were written by one author. A misreading of a protocol could be repeated in all three; the conformance suite and the AP2 SDK are the outside checks against that.
- The CI file has not been run on GitHub, because nothing was pushed. Its Python steps were run locally on Windows; Linux was not tried.
- Nobody has reviewed the code by hand.
