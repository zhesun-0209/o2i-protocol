"""Harness boundary checks using injected RPC and SDK objects."""

import asyncio
from collections import namedtuple
from types import SimpleNamespace
from uuid import uuid4

import pytest

from o2i.adapters import ClaudeResponse, CodexTurn
from o2i.model import Grant
from o2i.protocol import dispatch
from o2i.runtime import DENIED, STALE, UNSUPPORTED, Authority
from o2i.wire import RpcError


def submit(binding, text=None):
    return binding.execution.submit(
        "observer", str(uuid4()), "steer" if text else "interrupt", text
    )


def evidence(receipt):
    return [event["stage"] for event in receipt.evidence]


async def wait_for_stage(receipt, stage):
    async with asyncio.timeout(2):
        while stage not in evidence(receipt):
            assert not receipt.closed, evidence(receipt)
            await receipt.changed.wait()


def item(cid, thread_id="thread", turn_id="turn"):
    return {
        "threadId": thread_id,
        "turnId": turn_id,
        "item": {"type": "userMessage", "clientId": cid, "content": "private user input"},
    }


def ended(status, turn_id="turn"):
    return {"threadId": "thread", "turn": {"id": turn_id, "status": status}}


def test_observation_default_exposes_no_interventions():
    a = Authority()
    for binding in (
        CodexTurn(a, thread_id="thread", turn_id="turn"),
        ClaudeResponse(a),
    ):
        assert not binding.execution.modes
        with pytest.raises(RpcError) as error:
            submit(binding)
        assert error.value.code == UNSUPPORTED
    with pytest.raises(ValueError):
        CodexTurn(a, thread_id="", turn_id="turn")


async def test_codex_uses_exact_target_and_correlated_echo():
    sent = []

    async def rpc(method, params):
        sent.append((method, params))
        return {"turnId": "turn"}

    a = Authority()
    agent, context = a.agent("engineer"), a.context("workspace")
    binding = CodexTurn(
        a, thread_id="thread", turn_id="turn", rpc=rpc, agent=agent, context=context
    )
    x = binding.execution
    assert x.agent == agent and x.context == context
    r1 = submit(binding, "stay here")
    r2 = submit(binding, "stay here")
    await wait_for_stage(r2, "acknowledged")
    first, second = [params["clientUserMessageId"] for _, params in sent]
    assert first != second
    assert sent[0] == (
        "turn/steer",
        {
            "threadId": "thread",
            "expectedTurnId": "turn",
            "clientUserMessageId": first,
            "input": [{"type": "text", "text": "stay here"}],
        },
    )
    for params in [item(first, "other"), item(first, turn_id="later"), item(None)]:
        binding.notify("item/completed", params)
    assert evidence(r1) == ["accepted", "acknowledged"]
    binding.notify("item/started", item(second))
    binding.notify("item/completed", item(second))
    binding.notify("turn/completed", ended("completed"))
    binding.notify("item/completed", item(first))
    assert evidence(r1) == ["accepted", "acknowledged", "unknown"]
    assert evidence(r2) == ["accepted", "acknowledged", "delivered"]
    assert "private" not in str(x.events) and "stay here" not in str(x.events)
    with pytest.raises(RpcError) as error:
        submit(binding, "do not fall through to a new turn")
    assert error.value.code == STALE and len(sent) == 2


async def test_codex_echo_can_precede_rpc_return():
    async def rpc(method, params):
        binding.notify("item/completed", item(params["clientUserMessageId"]))
        return {"turnId": "turn"}

    binding = CodexTurn(Authority(), thread_id="thread", turn_id="turn", rpc=rpc)
    receipt = submit(binding, "go")
    await wait_for_stage(receipt, "delivered")
    assert evidence(receipt) == ["accepted", "delivered"]


async def test_codex_two_observers_only_one_can_steer():
    calls = []

    async def rpc(method, params):
        calls.append((method, params))
        return {"turnId": "turn"}

    owner = Authority()
    binding = CodexTurn(owner, thread_id="thread", turn_id="turn", rpc=rpc)
    ref = binding.execution.ref
    target = {"target": ref.wire()}
    reader = Grant({"observe.status", "observe.events"}, {ref})
    reviewer = Grant(reader.scopes | {"intervene.steer"}, {ref})
    binding.notify("item/started", item(None))
    for peer, allowed in [(reader, []), (reviewer, ["steer"])]:
        status = await dispatch(owner, peer, "execution.get", target)
        assert status["modes"] == ["interrupt", "steer"]
        assert status["allowed"] == allowed
        page = await dispatch(owner, peer, "events.read", target)
        assert page["items"][-1]["type"] == "activity"

    key = str(uuid4())
    params = dict(target, id=key, mode="steer", text="Check the units")
    with pytest.raises(RpcError) as error:
        await dispatch(owner, reader, "intervention.submit", params)
    assert error.value.code == DENIED
    assert not calls and not binding.execution.receipts
    await dispatch(owner, reviewer, "intervention.submit", params)
    await wait_for_stage(binding.execution.receipts[key], "acknowledged")
    assert len(calls) == 1 and calls[0][0] == "turn/steer"
    binding.notify("turn/completed", ended("completed"))


async def test_codex_queued_steer_expires_when_the_thread_advances():
    calls = []

    async def rpc(method, params):
        calls.append(params["expectedTurnId"])
        return {"turnId": params["expectedTurnId"]}

    owner = Authority()
    context = owner.context("draft")
    first = CodexTurn(owner, thread_id="thread", turn_id="turn", context=context, rpc=rpc)
    pending = submit(first, "E1 only")
    # The native terminal event arrives before the scheduled callback can run.
    first.notify("turn/completed", ended("completed"))
    second = CodexTurn(owner, thread_id="thread", turn_id="later", context=context, rpc=rpc)
    await asyncio.sleep(0)
    assert evidence(pending) == ["accepted", "stale"] and not calls
    assert second.execution.state == "active" and not second.execution.receipts
    current = submit(second, "E2 only")
    await wait_for_stage(current, "acknowledged")
    assert calls == ["later"]
    second.notify("turn/completed", ended("completed", "later"))


async def test_codex_mismatched_rpc_result_never_confirms_delivery():
    async def rpc(method, params):
        return {"turnId": "different"}

    binding = CodexTurn(Authority(), thread_id="thread", turn_id="turn", rpc=rpc)
    receipt = submit(binding, "go")
    await wait_for_stage(receipt, "unknown")
    assert evidence(receipt) == ["accepted", "unknown"]


@pytest.mark.parametrize("outcome,stage", [("interrupted", "interrupted"), ("completed", "stale")])
async def test_codex_interrupt_waits_for_target_terminal_event(outcome, stage):
    async def rpc(method, params):
        assert method == "turn/interrupt" and params == {"threadId": "thread", "turnId": "turn"}
        return {}

    binding = CodexTurn(Authority(), thread_id="thread", turn_id="turn", rpc=rpc)
    receipt = submit(binding)
    await wait_for_stage(receipt, "acknowledged")
    binding.notify("turn/completed", ended("interrupted", "earlier"))
    assert binding.execution.state == "active" and not receipt.closed
    binding.notify("turn/completed", ended(outcome))
    assert binding.execution.state == outcome
    assert evidence(receipt) == ["accepted", "acknowledged", stage]


@pytest.mark.parametrize(
    "subtype,error,reason,state",
    [
        ("error_during_execution", True, "aborted_streaming", "interrupted"),
        ("error_during_execution", True, "aborted_tools", "interrupted"),
        ("error_during_execution", True, None, "failed"),
        ("success", True, "api_error", "failed"),
        ("success", False, "completed", "completed"),
    ],
)
async def test_claude_uses_only_explicit_terminal_evidence(subtype, error, reason, state):
    calls = []

    async def interrupt():
        calls.append("interrupt")

    binding = ClaudeResponse(Authority(), exclusive_client=SimpleNamespace(interrupt=interrupt))
    with pytest.raises(RpcError) as denied:
        submit(binding, "cannot target this response")
    assert denied.value.code == UNSUPPORTED
    receipt = submit(binding)
    await wait_for_stage(receipt, "acknowledged")
    assert calls == ["interrupt"] and binding.execution.state == "active"
    result = SimpleNamespace(
        subtype=subtype, is_error=error, terminal_reason=reason, result="private"
    )
    binding.result(result)
    assert binding.execution.state == state and receipt.closed
    assert ("interrupted" in evidence(receipt)) == (state == "interrupted")
    assert "private" not in str(binding.execution.events)
    with pytest.raises(RpcError):
        submit(binding)
    assert len(calls) == 1


async def test_claude_result_before_dispatch_leaves_session_untouched():
    calls = []

    async def interrupt():
        calls.append("interrupt")

    binding = ClaudeResponse(Authority(), exclusive_client=SimpleNamespace(interrupt=interrupt))
    receipt = submit(binding)
    binding.result(SimpleNamespace(subtype="success", is_error=False))
    await asyncio.sleep(0)
    assert evidence(receipt) == ["accepted", "stale"] and not calls


def operations(binding):
    return [
        (row["type"], row["data"])
        for row in binding.execution.events
        if row["type"].startswith("operation.")
    ]


@pytest.mark.parametrize(
    "status,outcome",
    [
        ("completed", "succeeded"),
        ("failed", "failed"),
        ("declined", "denied"),
        ("cancelled", "cancelled"),
        (None, "unknown"),
        ("future_status", "unknown"),
    ],
)
def test_codex_command_outcome_is_independent_of_item_completion(status, outcome):
    b = CodexTurn(Authority(), thread_id="thread", turn_id="turn")
    command = dict(id="secret-id", type="commandExecution", command="secret-cmd", cwd="secret-dir")
    frame = dict(threadId="thread", turnId="turn", item=command)
    b.notify("item/started", dict(frame, turnId="previous"))
    b.notify("item/started", dict(frame, threadId="other"))
    assert not operations(b)
    for _ in range(2):
        b.notify("item/started", frame)
    command.update(status=status, aggregatedOutput="secret-output")
    for _ in range(2):
        b.notify("item/completed", frame)
    b.notify("item/started", frame)
    (first, request), (last, result) = operations(b)
    assert (first, last) == ("operation.requested", "operation.ended")
    assert request["kind"] == "execute"
    assert result == dict(request, outcome=outcome)
    assert "secret" not in str(b.execution.events)


def test_codex_late_attach_does_not_invent_requests():
    b = CodexTurn(Authority(), thread_id="thread", turn_id="turn")
    frame = dict(threadId="thread", turnId="turn")
    b.notify("item/completed", dict(frame, item={"type": "fileChange"}))
    b.notify("item/completed", dict(frame, item={"type": "fileChange", "id": "private"}))
    ((event, result),) = operations(b)
    assert event == "operation.ended" and result["kind"] == "write"
    assert result["outcome"] == "unknown"
    assert "private" not in str(result)


ToolUseBlock = namedtuple("ToolUseBlock", "id name input")
ToolResultBlock = namedtuple("ToolResultBlock", "tool_use_id content is_error")


def test_claude_correlates_parallel_calls_and_ignores_replay():
    binding = ClaudeResponse(Authority())
    first = ToolUseBlock("private-1", "Read", "private-input")
    second = ToolUseBlock("private-2", "Bash", "private-input")
    a = ToolResultBlock(first.id, "private error", False)
    b = ToolResultBlock(second.id, "private success", True)
    for block in (first, first, second, b, b, a, first):
        binding.block(block)
    (_, read), (_, command), (_, command_end), (_, read_end) = operations(binding)
    assert read["operation_id"] != command["operation_id"]
    assert read["kind"] == "read" and command["kind"] == "execute"
    assert command_end == dict(command, outcome="failed")
    assert read_end == dict(read, outcome="succeeded")
    assert "private" not in str(binding.execution.events)


def test_claude_no_guess_on_missing_status_or_unmatched_result():
    b = ClaudeResponse(Authority())
    b.block(ToolResultBlock("private-id", "ran successfully", None))
    b.block(SimpleNamespace(text="private"))
    b.result(SimpleNamespace(subtype="success", is_error=False))
    b.block(ToolUseBlock("later", "Read", "private"))
    ((event, result),) = operations(b)
    assert event == "operation.ended"
    assert result["kind"] == "other" and result["outcome"] == "unknown"
    assert "private" not in str(b.execution.events)
