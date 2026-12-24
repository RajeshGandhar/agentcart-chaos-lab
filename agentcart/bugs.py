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


def owner(bug: str) -> str:
    return bug.split("_", 1)[0]
