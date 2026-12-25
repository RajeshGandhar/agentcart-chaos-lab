"""Every measured number in the README must be the one in results/."""

import json

from conftest import ROOT

README = (ROOT / "README.md").read_text(encoding="utf-8")


def load(name: str) -> dict:
    return json.loads((ROOT / "results" / name).read_text(encoding="utf-8"))


def test_readme_numbers_match_the_result_files():
    clean, bugs, replay = load("clean_purchases.json"), load("planted_bugs.json"), load("replay.json")
    verdicts, suite, search = load("verdicts.json"), load("conformance.json"), load("exploration.json")
    versus, sample = load("suite_vs_lab.json"), load("adapter.json")["reports"][2]
    first, second, last = (load(f"judge/{n}.json") for n in ("round1-frozen-judge", "round2-first-try", "round2-final-judge"))
    two_orders = last["by_case"]["shop_two_orders_one_payment"]
    seeds = load("other_seeds.json")
    steps = max(r["lab_events"] for r in versus["rows"])
    expected = [
        f"suite noticed {versus['suite_notices']}. This lab found all {versus['lab_finds']}**",
        f"shrank each one to a story of {steps} steps",
        f"{clean['bought']} of {clean['purchases']} completed, {clean['rules_broken']} rules broken",
        f"{clean['http_bought']} of {clean['http_purchases']} through",
        f"{bugs['found']} of {bugs['planted']}, longest shrunk story {bugs['most_events']} events",
        f"{replay['identical']} of {replay['replays']} identical",
        f"{verdicts['agree']} of {verdicts['disputes']} disputes ({verdicts['agreement_pct']}%)",
        f"{verdicts['false_accusations']} of {verdicts['controls']} faultless runs",
        f"{suite['passed']} passed, {suite['failed']} failed, {len(suite['gaps'])} not run",
        f"{search['distinct']} different ones, {search['reference_failures']} broke a rule",
        f"Of {search['schedules']:,} schedules, {search['with_a_message_fault']} aim a fault",
        f"In {search['at_least_one_met_its_message']} at least one of those messages came",
        f"in {search['every_message_fault_met_its_message']} all of them did",
        f"**{first['agreement_pct']:.1f}%** ([{first['disputes']} disputes]",
        f"**{second['agreement_pct']:.1f}%**",
        f"[{second['disputes']} disputes]",
        f"({two_orders[0]} of {two_orders[1]} in",
        f"it played {sample['stories']} stories, {sample['orders']} of which ended in an order, and found no broken rule",
        f"with {len(seeds['seeds'])} seeds that are used nowhere else in this repository",
        f"{seeds['found']} of {seeds['searches']} searches found their bug",
        f"the longest shrunk story has {seeds['most_events']} events",
        f"and {seeds['reference_failures']} of {seeds['reference_schedules']} more schedules broke a rule",
    ]
    assert sample["findings"] == [] and versus["shop_bugs"] == versus["lab_finds"] == 7
    assert load("model_eval.json")["status"] == "not run"
    assert [text for text in expected if text not in README] == []
