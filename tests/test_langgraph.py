"""Binding invariants. No LangGraph installation or server required."""

import asyncio
from types import SimpleNamespace

import pytest

from o2i import Authority, Grant, Remote, RpcError
from o2i.adapters.langgraph import LangGraphRun
from o2i.protocol import dispatch
from o2i.reviewer import Reviewer
from o2i.runtime import DENIED, STALE, UNSUPPORTED

READ = {"observe.status", "observe.events"}


def peer(host, scopes, *resources):
    grant = Grant(scopes, subject="reviewer", resources=set(resources))

    async def call(method, params):
        return await dispatch(host, grant, method, params)

    return Remote(SimpleNamespace(call=call), host.id)


def test_subgraphs_replay_late_attach_and_privacy():
    run = LangGraphRun(Authority(), run_id="private-run")
    work = run.execution
    task = {"id": "private-task", "name": "private-node"}
    start = {**task, "input": "private-input", "triggers": ["private-trigger"]}
    end = {**task, "error": "private-error", "interrupts": [], "result": "private-output"}
    for data in (start, start, end, end, start):
        run.observe({"type": "tasks", "ns": ("private-child",), "data": data})
    run.observe(SimpleNamespace(event="tasks|private-sibling", data=end))
    _, request, result, other = work.events
    assert request["type"] == "operation.requested"
    assert result["data"]["operation_id"] == request["data"]["operation_id"]
    assert result["data"]["operation_id"] != other["data"]["operation_id"]
    assert "private" not in str(work.events)
    for data in ({**end, "run_id": "wrong"}, task, {**end, "interrupts": None}):
        run.observe({"type": "tasks", "data": data})
    run.observe({"type": "values", "data": end})
    run.observe({"type": "end", "data": {"status": "success"}})
    assert work.cursor == 4 and work.state == "active"
    run.observe({"type": "gap", "data": {"metadata": "private"}})
    assert work.events[-1]["type"] == "langgraph.gap" and not work.events[-1]["data"]


async def test_observe_and_message_grants_do_not_grant_control():
    host = Authority()
    actor, ctx = host.agent("Agent"), host.context("Thread")
    box = host.inbox(actor, context=ctx)
    run = LangGraphRun(host, run_id="a", agent=actor, context=ctx)
    ref = run.execution.ref
    run.observe(
        {"type": "tasks", "data": {"id": "x", "error": "err", "interrupts": [], "result": {}}}
    )
    remote = peer(host, READ | {"message.send"}, ref, actor)  # Missing the context.
    (row,) = await Reviewer(remote, ref, notify=actor, context=ctx).review()
    assert row["action"] == "rejected" and row["code"] == DENIED and not box.items
    with pytest.raises(RpcError) as denied:
        await remote.interrupt(ref)
    assert denied.value.code == DENIED
    privileged = peer(host, READ | {"intervene.steer", "intervene.interrupt"}, ref)
    for call in (privileged.interrupt(ref), privileged.steer(ref, "correction")):
        with pytest.raises(RpcError) as unsupported:
            await call
        assert unsupported.value.code == UNSUPPORTED


@pytest.mark.parametrize(
    ("native", "state", "last"),
    [
        ("success", "completed", "stale"),
        ("interrupted", "interrupted", "interrupted"),
        ("timeout", "failed", "unknown"),
        ("error", "failed", "unknown"),
    ],
)
async def test_cancel_is_scoped_and_ack_is_not_a_terminal_result(native, state, last):
    calls = []

    async def cancel(*args, **kwargs):
        calls.append((args, kwargs))

    host = Authority()
    old, new = [LangGraphRun(host, thread_id="t", run_id=r, cancel=cancel) for r in ("old", "new")]
    ref = old.execution.ref
    remote = peer(host, READ | {"intervene.interrupt"}, ref)
    sent = await remote.interrupt(ref)
    await asyncio.sleep(0)
    assert calls == [(("t", "old"), {"wait": False, "action": "interrupt"})]
    terminal = {"run_id": "old", "thread_id": "t", "status": native}
    old.status({**terminal, "thread_id": "other"})
    old.status({**terminal, "run_id": "new"})
    old.status({**terminal, "status": "running"})
    old.observe({"type": "end", "ns": ("child",), "data": terminal})
    receipt = await remote.receipt(ref, sent["id"])
    assert receipt["evidence"][-1]["stage"] == "acknowledged" and not receipt["closed"]
    old.status(terminal)
    old.observe({"type": "gap", "data": {}})
    assert old.execution.state == state and old.execution.events[-1]["type"] == "execution.ended"
    assert (await remote.receipt(ref, sent["id"]))["evidence"][-1]["stage"] == last
    with pytest.raises(RpcError) as error:
        await remote.interrupt(ref)
    assert error.value.code == STALE
    assert len(calls) == 1 and new.execution.state == "active" and not new.execution.receipts
