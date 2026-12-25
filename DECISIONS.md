# Decisions

Each entry: what was chosen, what else was possible, why.

1. **UCP `2026-08-25` and AP2 `v0.2.0`.** These were the newest published versions on 2026-12-24. The official sample shop still speaks `2026-04-08`, and the
   suite's sample input names that version too; we set it to ours. All pins are in `agentcart/versions.py`.
2. **One implementation, two drivers.** Shop, provider and agent are generators that yield "call", "sleep" and "spawn". A simulator runs them on virtual
   time; an HTTP host runs each as its own process. The other choice, only real processes, gives a few schedules a second and no exact replay.
   The cost is that the simulator could differ from reality, so `tests/test_processes.py` runs the same stories both ways.
3. **Faults are addressed by message label** (`p1:charge:2:q` = purchase p1, second charge message, request leg), not by time or by position in a random
   stream. A label keeps its meaning when other events are removed. That is what lets the shrinker work.
4. **Every purchase counts as an event** in the "8 events or fewer" limit. Counting only faults would make the numbers look better.
5. **Fixed-nonce signatures (RFC 6979) in the simulator only.** Replays are compared byte for byte, signatures included. The HTTP processes use random nonces.
   All keys are derived from labels and are test keys.
6. **`checkout_jwt` is UCP's detached signature with its payload put back.** UCP never says which bytes AP2's checkout JWT is. This choice needs no second
   signature, and matches the open proposal [ucp#905](https://github.com/Universal-Commerce-Protocol/ucp/issues/905).
7. **Receipts refer to a mandate as the AP2 text says**, by hashing the whole closed mandate. The SDK samples differ ([AP2#405](https://github.com/google-agentic-commerce/AP2/issues/405)).
8. **The provider enforces only what AP2 requires.** Accepting each mandate once is an obvious extra. It is off by default, and measured instead: with it, none of the
   15 planted bugs becomes fully harmless, though the repeated-charge bugs fail less often (`results/single_use.json`).
9. **Refunds are rounded once, in the buyer's favour.** The buyer never pays for a fraction of an item that was not sent.
10. **Truth in a dispute is a counterfactual.** The party at fault is the one whose repair makes the failure go away. The judge never sees it. The judge gets
    a JSON file of signed messages, a signed bank statement and public keys; a test checks that its code cannot import anything else.
11. **Evidence is damaged on purpose**: complete, withheld by the party at fault, forged by the party at fault, or with one record in ten missing. A judge scored only on
    complete files would look better than it is.
12. **Judge scored first on misbehaviour it was not written for.** Two batches of new bugs were written after the judge, and it was scored on them before any fix.
    Those first scores are in the README next to the acceptance score. The scores after each fix are kept in separate files and are not called unseen.
13. **No blame without a record, with one burden of proof.** If nobody's signed records show a breach, the judge names nobody. But the bank statement is itself a signed record, and whoever moved or kept money must be able to show why. A party that cannot is named.
    So a file with missing records can still point at the wrong party. Where the remaining records show that a request existed and is only missing, the judge names nobody for it.
14. **A bug counts as found only if the reference system survives the same schedule.** So the bug is the cause, not the fault.
15. **For the conformance suite the shop runs as `Storefront`**, a subclass with buyer details, delivery options, signed webhooks and the suite's test card. The money code is the same
    class. The test card has no mandate, so the provider accepts it only when a test switch is on. Cart, account linking, payment terms, product
    lookup and the MCP transport are not offered: they add no new way for money to go wrong. Each skipped test is listed in `results/conformance.json`.
16. **The adapter makes faults from the client side** (repeats, races, new keys, cancels). To a shop, a client that lost a reply is the same as one that asks again. It works on any shop
    without access to its insides. It accepts only `localhost` and written-out loopback addresses over plain HTTP. Names are not looked up, because a name can change where it points. There is no switch to change that. A run in which no order was ever
    confirmed ends with an error, because it proves nothing.
17. **Fault-free HTTP purchases run at twice real speed, not ten times.** At ten times, a 1.5 second timeout is 150 ms, and a busy computer causes timeouts of its own. That happened
    in the first `verify.py` run: 96 of 100 completed and no money rule broke. A run called fault-free must not add faults.
18. **52,000 schedules are run so that more than 50,000 are different,** and 1,100 in the fast check for 1,000. A repeat should not count. Only the full search also runs every small schedule (one or two message faults). In a short run they would crowd out the other
    kinds of fault. Both runs fail if any kind of fault was never delivered.
19. **The model planner has no fallback model.** A refusal is a result of the model under test. Before each call, its worst possible cost must fit under the 5 dollar cap; a call that fails is booked at that worst cost.
20. **Git identity** in this repository is a placeholder, so that no personal address enters the history. Change it before publishing.
21. **Currency rounding is a limit of the card network.** The fault says that the provider can take only multiples of 5, 10 or 100 minor units. This happens: Stripe, for example, takes Ugandan shillings only in
    [multiples of 100](https://docs.stripe.com/currencies). The provider refuses other amounts instead of changing them, the shop offers a total rounded down, and the buyer's agent signs again. Refunds are rounded up. No party ever
    charges an amount that was not signed. Prices are also converted to each currency's own minor unit, at invented rates.
22. **The signed checkout is the yardstick for an order,** not the shop's own order. The first version compared the shop's order with itself, so a shop could swap the goods after payment and nobody noticed. A review found this.
23. **The 300 disputes are all real failures.** 100 runs in which nothing went wrong are judged separately, to count false accusations.
24. **INTERVIEW.md is not kept in this repository.** CLAUDE.md asks for it. It holds the owner's own notes for explaining the project, and nothing the project needs, so it stays with the owner.
