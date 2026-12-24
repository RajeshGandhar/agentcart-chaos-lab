"""The fifteen planted bugs. Each is a small, realistic mistake switched on by name."""

BUGS: dict[str, str] = {
    "shop_new_key_on_retry": "After a lost payment reply the shop retries with a fresh idempotency key.",
    "shop_confirms_on_timeout": "The shop confirms the order when the payment provider does not answer.",
    "shop_gives_up_on_timeout": "The shop treats a lost payment reply as a failed payment and forgets it.",
    "shop_repeats_complete": "The shop runs a repeated complete request again instead of replaying its answer.",
    "shop_no_refund_on_short_ship": "The shop ships fewer units than were paid for and refunds nothing.",
    "shop_rounds_refund_per_unit": "The shop rounds the refund down on every missing unit, not once.",
    "shop_cancels_during_payment": "The shop accepts a cancel while a payment is in flight and drops the result.",
    "psp_ignores_idempotency_key": "The provider charges again when a request is repeated.",
    "psp_ignores_expiry": "The provider accepts an expired mandate.",
    "psp_ignores_amount": "The provider does not compare the amount with the mandate.",
    "psp_replays_as_declined": "The provider answers a repeated charge with 'declined' although it took the money.",
    "psp_forgets_refund": "The provider signs a refund receipt but moves no money.",
    "agent_rebuys_after_timeout": "The agent starts a second purchase when the first gives no answer.",
    "agent_obeys_page_text": "The agent follows instructions hidden in product text.",
    "agent_signs_without_checking": "The agent signs whatever the shop quotes without comparing it with the request.",
}

# Written after the judge was frozen (see git history) and never used to tune it. They measure
# whether the judge reasons from the rules or has only learned the fifteen bugs above.
UNSEEN: dict[str, str] = {
    "shop_confirms_declined": "The shop confirms the order although the provider declined.",
    "shop_hides_success": "The shop is told the payment succeeded and tells the agent it failed.",
    "shop_refunds_half": "The shop refunds half of what it owes for missing goods.",
    "psp_receipt_without_money": "The provider signs a success receipt and moves no money.",
    "psp_charges_again_later": "The provider repeats a charge by itself some time later.",
    "psp_overcharges": "The provider takes one per cent more than the amount asked for.",
    "agent_buys_twice": "The agent runs the same request as two parallel purchases.",
}

# A second batch, written after the judge was corrected on the first one.
UNSEEN2: dict[str, str] = {
    "shop_refund_gives_up": "The shop asks for a refund once and forgets it when no answer comes.",
    "shop_two_orders_one_payment": "The shop confirms two orders for one payment.",
    "psp_declines_then_charges": "The provider signs a refusal and takes the money ten seconds later.",
    "psp_charges_at_random_key": "The provider mixes up two buyers' answers and repeats a charge under a new key.",
    "agent_buys_again_after_success": "The agent reuses a mandate that has already paid for an order.",
}


# Found by a review: the rules and the judge used to miss these. They were fixed with these two in
# view, so a score on them says nothing about unseen misbehaviour.
REVIEW: dict[str, str] = {
    "shop_swaps_after_signing": "The shop replaces the goods in the order after the buyer has signed and paid.",
    "shop_shrinks_order": "The shop rewrites a paid order to one unit at the full price.",
}


def owner(bug: str) -> str:
    return bug.split("_", 1)[0]
