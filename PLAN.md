# Plan

## Architecture

```
            agentcart/shop.py      agentcart/psp.py      agentcart/agent.py
                    \                    |                    /
                     party cores: generators that yield Call / Sleep / Spawn
                    /                                          \
   agentcart/sim.py (virtual time, one process)     agentcart/net.py (HTTP, one process per party)
          |                                                     |
   faults.py: a schedule is a list of events           proxy applies the same schedule
          |                                                     |
          +--------------------> world state + journals <-------+
                                     |            |
                        rules.py (sees the ledger)   verdict.py (sees signed records only)
                                     |            |
                 explore.py + shrink.py         timeline.py
```

The same shop, provider and agent code runs in both modes. The simulator makes 50,000 schedules cheap and replayable;
the HTTP mode shows the results hold for real processes, and is what the official conformance suite talks to.

## Risks and answers

| Risk | Answer |
| --- | --- |
| Drafts move | Pin versions and commits in one file, `agentcart/versions.py`. |
| Our mandates are private inventions | Verify them with the official AP2 SDK at the pinned commit. |
| The simulator is not like real processes | Run the same schedules in both modes and compare the outcomes. |
| The rules never fire | Fifteen planted bugs, each found by the same general explorer. |
| The judge peeks at the truth | It receives serialised signed records and public keys only. Its rules are written on development seeds and scored on other seeds. |
| Shrinking to 8 events is trivial if events are defined loosely | An event is any purchase, fault, price or stock change. Purchases count. |

## Order of work

1. Signatures, mandates, receipts. 2. Party cores. 3. Simulator and faults. 4. Money rules. 5. Explorer, planted bugs, shrinker.
6. Verdict and timeline. 7. HTTP mode, proxy, adapter. 8. Conformance. 9. `verify.py`, then the documents.
