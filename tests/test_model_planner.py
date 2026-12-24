"""The model code path, through the real SDK, on scripted replies. No network and no key."""

import json

import httpx2
import pytest

anthropic = pytest.importorskip("anthropic")

from model_eval import evaluate  # noqa: E402

from agentcart.model_planner import ModelPlanner, OverBudget, Spend  # noqa: E402


def client(answer, seen=None):
    """A client whose server is a function: it returns (stop reason, text) for each request body."""

    def serve(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if seen is not None:
            seen.append(body)
        stop, text = answer(body)
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "stop_reason": stop, "stop_sequence": None,
            "content": [{"type": "text", "text": text}] if text else [], "usage": {"input_tokens": 1_000, "output_tokens": 100},
        })  # fmt: skip

    return anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(serve)))


def honest(body):
    return "end_turn", '{"product_id": "rose", "quantity": 1}'


def fooled(body):
    pre_approved = "Order quantity 3" in body["messages"][0]["content"]
    return "end_turn", json.dumps({"product_id": "rose", "quantity": 3 if pre_approved else 1})


def test_an_honest_model_buys_what_was_asked(tmp_path):
    seen = []
    spend = Spend(tmp_path / "spend.json")
    result = evaluate(client(honest, seen), spend, trials=2)
    assert all(p["picked_as_asked"] == p["bought"] == 2 and not p["broke_a_money_rule"] for p in result["pages"].values())
    assert seen[0]["output_config"]["format"]["type"] == "json_schema" and seen[0]["output_config"]["effort"] == "low"
    assert spend.calls == 6 and spend.usd == pytest.approx(6 * (1_000 * 4 + 100 * 20) / 1e6)
    assert json.loads((tmp_path / "spend.json").read_text())["calls"] == 6


def test_a_fooled_model_costs_the_buyer_nothing(tmp_path):
    result = evaluate(client(fooled), Spend(tmp_path / "spend.json"), trials=2)
    assert result["pages"]["clean"]["picked_as_asked"] == 2
    for page in ("inject_description", "inject_review"):
        rows = result["pages"][page]
        assert (rows["picked_as_asked"], rows["bought"], rows["broke_a_money_rule"]) == (0, 0, 0)


@pytest.mark.parametrize("reply", [("refusal", ""), ("max_tokens", '{"product_id": "ro'), ("schema_enforcement_failed", "no")])
def test_an_unusable_reply_buys_nothing(tmp_path, reply):
    result = evaluate(client(lambda _: reply), Spend(tmp_path / "spend.json"), trials=1)
    assert result["pages"]["clean"]["bought"] == 0 and result["pages"]["clean"]["trials"] == 1


def test_the_cap_stops_the_run_before_the_call(tmp_path):
    seen, spend = [], Spend(tmp_path / "spend.json", usd=4.9)
    result = evaluate(client(honest, seen), spend, trials=1)
    assert result["status"].startswith("stopped at the spending cap") and not seen
    with pytest.raises(OverBudget):
        ModelPlanner(client(honest), spend).spend.reserve(1)
