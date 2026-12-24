"""The judge and the timeline see signed records and nothing else."""

import ast
import json

from conftest import ROOT

from agentcart.evidence import collect
from agentcart.faults import Buy, Event, Schedule
from agentcart.sim import run
from agentcart.timeline import render_html, render_text
from agentcart.verdict import judge

LOST_REPLY = Schedule((Buy("p1"),), (Event("lose", "p1:charge:1:r"),))


def imported_by(name: str, seen: set[str]) -> set[str]:
    """Every agentcart module that a module loads, directly or not."""
    tree = ast.parse((ROOT / "agentcart" / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module not in seen:
            seen.add(node.module)
            imported_by(node.module, seen)
    return seen


def test_the_judge_cannot_reach_the_hidden_truth():
    assert imported_by("verdict", set()) == {"crypto", "mandates"}


def test_the_evidence_names_no_fault_and_no_bug():
    text = json.dumps(collect(run(LOST_REPLY, {"shop_new_key_on_retry"})))
    for secret in ("shop_new_key_on_retry", "p1:charge:1:r", '"lose"', "hostile"):
        assert secret not in text


def test_nobody_is_blamed_for_a_lost_reply():
    assert judge(collect(run(LOST_REPLY))).parties == set()


def test_the_shop_is_blamed_for_a_new_key():
    verdict = judge(collect(run(LOST_REPLY, {"shop_new_key_on_retry"})))
    assert verdict.parties == {"shop"} and verdict.breaches[0].rule == "charged_twice"


def test_changed_records_are_ignored_and_counted():
    evidence = collect(run(LOST_REPLY, {"shop_new_key_on_retry"}))
    for record in evidence["records"]:
        if record["holder"] == "shop":
            record["message"]["body"] = record["message"]["body"].replace('"amount":', '"amount":1')
    verdict = judge(evidence)
    assert verdict.ignored > 0 and verdict.parties == {"shop"}


def test_the_timeline_names_the_party_and_cites_the_records():
    evidence = collect(run(LOST_REPLY, {"shop_new_key_on_retry"}))
    text, page = render_text(evidence), render_html(evidence, "Two charges <for> one order")
    assert "Shop broke the rule: The buyer is never charged twice" in text
    cited = judge(evidence).breaches[0].records
    assert cited and all(ref in page for ref in cited)
    assert "&lt;for&gt;" in page and "<script" not in page and page.count("<tr class=cited>") == len(cited)


def test_the_shop_is_blamed_for_changing_a_signed_order():
    for bug in ("shop_swaps_after_signing", "shop_shrinks_order"):
        verdict = judge(collect(run(Schedule((Buy("p1", quantity=3),)), {bug})))
        assert verdict.parties == {"shop"} and "Changed the order" in verdict.breaches[0].reason, bug


def test_a_missing_request_is_not_held_against_the_provider():
    """The shop asked twice under two keys, and one request is missing from the file."""
    evidence = collect(run(Schedule((Buy("p1"),), (Event("lose", "p1:charge:1:r"),)), {"shop_new_key_on_retry"}))
    asked = [r for r in evidence["records"] if r["message"].get("path") == "/charges"]
    first = asked[0]["message"]["headers"]["signature"]
    evidence["records"] = [r for r in evidence["records"] if r["message"]["headers"]["signature"] != first]
    assert "psp" not in judge(evidence).parties
