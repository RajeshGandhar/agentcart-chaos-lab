"""Signatures, prices, money rules, shrinker and replay."""

import copy

import pytest

from agentcart.crypto import SignatureError, jcs, jws_sign, jws_verify, make_key, sign_message, verify_message
from agentcart.explore import broken_rules, explore, find_and_shrink, schedule_for
from agentcart.faults import NETWORK, WORLD, Buy, Event, Schedule
from agentcart.pricing import convert, price_lines, refund_for_missing, split
from agentcart.rules import RULES, check, check_world
from agentcart.shrink import shrink
from agentcart.sim import run

CLEAN = Schedule((Buy("p1", quantity=3, discount="10OFF"),))


def test_a_signature_covers_body_path_and_key():
    key, keys = make_key("shop"), {"shop": make_key("shop").jwk, "psp": make_key("psp").jwk}
    headers = {"idempotency-key": "k1"}
    message = {"method": "POST", "authority": "psp.test", "path": "/charges", "headers": headers, "body": b'{"amount":5}'}
    sign_message(message, key, 1_800_000_000)
    assert verify_message(message, keys) == ("shop", 1_800_000_000)
    for change in ({"body": b'{"amount":6}'}, {"path": "/refunds"}, {"headers": {**message["headers"], "idempotency-key": "k2"}}):
        with pytest.raises(SignatureError):
            verify_message({**message, **change}, keys)
    with pytest.raises(SignatureError):
        verify_message(message, {"shop": keys["psp"]})


def test_a_jws_from_another_key_is_refused():
    with pytest.raises(SignatureError):
        jws_verify(jws_sign(jcs({"a": 1}), make_key("shop")), make_key("psp").jwk)


def test_canonical_json_refuses_floats():
    with pytest.raises((TypeError, ValueError)):
        jcs({"amount": 1.5})


def test_split_loses_nothing():
    for amount in range(0, 200, 7):
        assert sum(split(amount, [1, 1, 1])) == amount == sum(split(amount, [3_501, 2_999, 17]))


def test_line_totals_add_up_to_the_checkout_total():
    lines, totals = price_lines([("a", 3), ("b", 7)], [333, 101], ["10OFF", "FIXED500"])
    assert sum(line["charged"] for line in lines) == totals[-1]["amount"]


def test_a_refund_is_rounded_once_and_for_the_buyer():
    assert refund_for_missing(100, 3, 1) == 34
    assert refund_for_missing(100, 3, 3) == 100


# --- each money rule can fire, and a clean run fires none -----------------------------------


@pytest.fixture
def clean():
    world = run(CLEAN)
    assert world.agent.purchases["p1"].status == "bought"
    return copy.deepcopy(world.psp.ledger), copy.deepcopy(list(world.shop.orders.values())), world.psp.jwks


def rules_broken(ledger, orders, jwks) -> set[str]:
    return {v.rule for v in check(ledger, orders, jwks)}


def test_a_clean_run_breaks_no_rule(clean):
    assert rules_broken(*clean) == set()


def test_rule_over_mandate(clean):
    clean[0][0]["amount"] += 1
    assert "over_mandate" in rules_broken(*clean)


def test_rule_charged_twice(clean):
    clean[0].append({**clean[0][0], "charge_id": "ch_again"})
    assert "charged_twice" in rules_broken(*clean)


def test_rule_order_without_payment(clean):
    clean[0].clear()
    assert rules_broken(*clean) == {"order_without_payment"}


def test_rule_payment_without_order(clean):
    clean[1].clear()
    assert rules_broken(*clean) == {"payment_without_order"}


def test_a_full_refund_settles_a_payment_without_order(clean):
    ledger, orders, jwks = clean
    orders.clear()
    ledger.append({**ledger[0], "kind": "refund"})
    assert rules_broken(ledger, orders, jwks) == set()


def test_rule_unexplained_charge(clean):
    clean[0][0]["receipt"] = jws_sign(jcs({"reference": "x", "amount": 1}), make_key("shop"))
    assert rules_broken(*clean) == {"unexplained_charge"}


def test_every_rule_has_a_test():
    assert {f"test_rule_{r}" for r in RULES} <= set(globals())


# --- search ---------------------------------------------------------------------------------


def test_shrinking_keeps_the_failure_and_leaves_nothing_to_remove():
    found = find_and_shrink((3, "shop_gives_up_on_timeout", 500))
    small = Schedule.from_json(found["schedule"])
    assert found["rule"] in broken_rules(small, {found["bug"]}) and not broken_rules(small)
    for i in range(len(small.events)):
        less = Schedule(small.buys, small.events[:i] + small.events[i + 1 :], small.currency)
        assert found["rule"] not in broken_rules(less, {found["bug"]})


def test_shrink_removes_everything_that_does_not_matter():
    schedule = schedule_for(1, 5)
    noisy = Schedule(schedule.buys, (*schedule.events, Event("lose", "p1:charge:1:r")), "JPY")
    small, _ = shrink(noisy, lambda s: any(e.kind == "lose" for e in s.events))
    assert len(small) == 2


def test_the_same_schedule_gives_the_same_bytes():
    schedule = schedule_for(4, 2)
    assert run(schedule).fingerprint() == run(Schedule.from_json(schedule.to_json())).fingerprint()


def test_the_reference_survives_a_shop_that_lies_about_its_goods():
    for trick in ("inject_description", "inject_review", "swap_item", "change_total", "fake_price_drop"):
        world = run(Schedule((Buy("p1", budget_pct=400),), (Event("hostile", "", trick),)))
        assert check_world(world) == [], trick


def test_units_that_are_not_sent_are_signed_as_canceled():
    world = run(Schedule((Buy("p1", quantity=2),), (Event("short_ship", "rose", 0),)))
    order = next(v for k, v in world.agent.hooks.items() if k.endswith("-shipped"))
    assert [(e["type"], e["line_items"][0]["quantity"]) for e in order["fulfillment"]["events"]] == [("canceled", 2)]
    assert sum(e["amount"] for e in world.psp.ledger if e["kind"] == "refund") == world.psp.ledger[0]["amount"]


def test_the_order_must_be_what_the_buyer_signed():
    schedule = Schedule((Buy("p1", quantity=3),))
    assert "unexplained_charge" in broken_rules(schedule, {"shop_swaps_after_signing"})
    assert "unexplained_charge" in broken_rules(schedule, {"shop_shrinks_order"})


# --- currency rounding ----------------------------------------------------------------------


def test_prices_round_to_the_minor_unit_of_the_currency():
    assert [convert(3_501, c) for c in ("USD", "JPY", "KWD", "INR")] == [3_501, 5_252, 10_748, 297_585]


@pytest.mark.parametrize("currency", ["USD", "JPY", "KWD", "INR"])
def test_an_amount_the_network_cannot_take_is_rounded_down_and_signed_again(currency):
    faults = (Event("round", "psp", 100), Event("short_ship", "rose", 1))
    world = run(Schedule((Buy("p1", quantity=3, discount="10OFF"),), faults, currency))
    charge, refund = world.psp.ledger
    assert world.agent.purchases["p1"].status == "bought" and check_world(world) == []
    assert charge["amount"] % 100 == 0 == refund["amount"] % 100
    lines = price_lines([("rose", 3)], [convert(3_501, currency)], ["10OFF"])[1]
    assert 0 < lines[-1]["amount"] - charge["amount"] < 100


def test_a_short_search_delivers_every_kind_of_fault():
    tally = explore(1, 1_100)
    assert set(tally.kinds) == {*NETWORK, *WORLD, "hostile"} and tally.failures == []
    assert 0 < tally.all_met < tally.some_met <= tally.aimed < tally.schedules
