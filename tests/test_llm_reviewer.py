"""A private excerpt is required and a model decision is never a native command."""

import json
from collections import namedtuple
from types import SimpleNamespace

import pytest

from examples.llm_reviewer import decide, parse_decision
from o2i import Authority
from o2i.adapters import ClaudeResponse, CodexTurn


class Model:
    def __init__(self, *, status=200, reason="stop"):
        self.sent = []
        self.status, self.reason = status, reason

    async def post(self, path, *, json):
        self.sent.append((path, json))
        result = {
            "finish_reason": self.reason,
            "message": {"content": '{"action":"abstain","text":""}'},
        }
        return SimpleNamespace(status_code=self.status, json=lambda: {"choices": [result]})


@pytest.mark.parametrize("harness", ["codex", "claude"])
async def test_operation_to_review(harness):
    owner = Authority()
    binding = (
        CodexTurn(owner, thread_id="t", turn_id="1")
        if harness == "codex"
        else ClaudeResponse(owner)
    )
    work = binding.execution
    work.publish("public", "reviewable excerpt")
    if harness == "codex":
        item = dict(
            type="dynamicToolCall",
            id="secret",
            arguments="private",
            success=False,
            status="completed",
        )
        params = dict(threadId="t", turnId="1", item=item)
        binding.notify("item/started", params)
        binding.notify("item/completed", params, artifact="public")
        # A private inference step must neither leak cadence nor change the review cursor.
        for method in ("item/started", "item/completed"):
            binding.notify(method, dict(params, item={"type": "reasoning", "text": "private"}))
    else:
        use = namedtuple("ToolUseBlock", "name id")
        result = namedtuple("ToolResultBlock", "tool_use_id is_error content")
        binding.block(use("validate", "secret"))
        binding.block(result("secret", True, "private"), artifact="public")
    event = work.events[-1]
    assert event["type"] == "operation.ended" and event["data"]["artifact"] == "public"
    assert "private" not in str(work.events) and "secret" not in str(work.events)
    client = Model()
    for missing in (None, "", "x" * 4097):
        assert await decide(client, "model", event, missing) is None
    assert not client.sent
    assert await decide(client, "model", event, "reviewable excerpt") is None
    ((route, body),) = client.sent
    assert route == "chat/completions"
    assert json.loads(body["messages"][1]["content"]) == {
        "kind": "other",
        "outcome": "failed",
        "evidence": "reviewable excerpt",
    }
    for invalid in (Model(status=503), Model(reason="length")):
        with pytest.raises((ValueError, RuntimeError)):
            await decide(invalid, "model", event, "excerpt")


def test_model_cannot_choose_an_effect_or_target():
    assert parse_decision('{"action":"advise","text":" Check this "}') == "Check this"
    for bad in (
        {"action": "advise", "text": "one", "target": "another"},
        {"action": "interrupt", "text": ""},
        {"action": "abstain", "text": "still send"},
        {"action": "advise", "text": " "},
        {"action": "advise", "text": "x" * 1025},
    ):
        with pytest.raises(ValueError):
            parse_decision(json.dumps(bad))


@pytest.mark.parametrize(
    ("status", "expected"), [("declined", "denied"), ("cancelled", "cancelled")]
)
def test_dynamic_failure_cannot_override_denial(status, expected):
    async def rpc(method, params):
        raise AssertionError

    turn = CodexTurn(Authority(), thread_id="t", turn_id="1", rpc=rpc)
    item = dict(type="dynamicToolCall", status=status, success=False, id="call")
    turn.notify("item/completed", dict(threadId="t", turnId="1", item=item))
    work = turn.execution
    assert work.events[-1]["data"]["outcome"] == expected
    work.finish()
    assert work.handler is None
    assert work.events[-1]["type"] == "execution.ended"
