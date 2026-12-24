"""The four HTTP processes tell the same story as the simulator."""

import pytest

from agentcart.adapter import NotLocal, Target, check_shop, require_local
from agentcart.evidence import collect
from agentcart.faults import Buy, Event, Schedule
from agentcart.lab import Lab
from agentcart.rules import check_world
from agentcart.sim import run
from agentcart.verdict import judge

STORIES = {
    "no fault": (Schedule((Buy("p1", quantity=2),)), set()),
    "new key after a lost reply": (Schedule((Buy("p1"),), (Event("lose", "p1:charge:1:r"),)), {"shop_new_key_on_retry"}),
    "buys again after silence": (
        Schedule((Buy("p1"),), tuple(Event("lose", f"p1:complete:{n}:r") for n in range(1, 7))),
        {"agent_rebuys_after_timeout"},
    ),
    "short delivery and a lost refund reply": (
        Schedule((Buy("p1", quantity=3),), (Event("short_ship", "rose", 1), Event("lose", "p1:refund:1:r"))),
        set(),
    ),
    "amounts are rounded and the refund too": (
        Schedule((Buy("p1", quantity=3),), (Event("round", "psp", 100), Event("short_ship", "rose", 1)), "KWD"),
        set(),
    ),
    "provider forgets the refund": (Schedule((Buy("p1", quantity=3),), (Event("short_ship", "rose", 0),)), {"psp_forgets_refund"}),
}


@pytest.fixture(scope="module")
def lab():
    with Lab() as running:
        yield running


@pytest.mark.parametrize("name", STORIES)
def test_processes_agree_with_the_simulator(lab, name):
    schedule, bugs = STORIES[name]
    world, outcome = run(schedule, bugs), lab.run(schedule, bugs)
    assert outcome.settled
    assert outcome.broken == {v.rule for v in check_world(world)}
    assert outcome.purchases == {k: p.status for k, p in world.agent.purchases.items()}
    assert judge(outcome.evidence).parties == judge(collect(world)).parties


def test_the_adapter_refuses_any_other_machine():
    for url in ("https://example.com", "http://192.0.2.1:80", "http://localhost.example.com", "https://127.0.0.1:1", "http:///x"):
        with pytest.raises(NotLocal):
            require_local(url)
    for url in ("http://127.0.0.1:1", "http://localhost:1", "http://[::1]:1"):
        require_local(url)


@pytest.fixture
def flowers(tmp_path):
    (tmp_path / "products.csv").write_text("id,title,price\nrose,Roses,3500\n", encoding="utf-8")
    (tmp_path / "inventory.csv").write_text("product_id,quantity\nrose,5000\n", encoding="utf-8")
    return tmp_path


def card(token):
    return {"id": "i1", "handler_id": "mock_payment_handler", "type": "card", "credential": {"type": "token", "token": token}}


@pytest.mark.parametrize(("bugs", "rules"), [((), set()), (("shop_repeats_complete",), {"charged_twice"})])
def test_the_adapter_judges_a_shop_from_outside(flowers, bugs, rules):
    from common import storefront

    with storefront(flowers, bugs=bugs) as url:
        target = Target("t", url["shop"], "rose", card("success_token"), card("fail_token"), f"{url['psp']}/_test/ledger")
        report = check_shop(target, seed=1, stories=8)
    assert rules <= {f["rule"] for f in report.findings} and bool(report.findings) == bool(rules)
    assert report.requests > 8 and report.orders > 0


def test_the_adapter_says_when_no_order_was_ever_confirmed(flowers):
    from common import storefront

    with storefront(flowers) as url:
        report = check_shop(Target("t", url["shop"], "rose", card("wrong"), card("fail_token")), seed=1, stories=3)
    assert report.orders == 0 and report.findings == []
