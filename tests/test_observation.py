"""Witnessed facts, late joining and scoped control requests."""

import asyncio
from uuid import uuid4

import pytest

from o2i import Authority, Grant, RpcError
from o2i.protocol import dispatch
from o2i.runtime import GAP, STALE


async def test_snapshot_after_retention_is_scoped_and_does_not_invent_history():
    host = Authority(retention=2)
    work = host.start(observations=("operations", "progress"))
    status = Grant({"observe.status"})
    observer = Grant({"observe.status", "observe.events"})
    params = {"target": work.ref.wire()}
    work.operation("a", "execute", "requested")
    work.operation("b", "execute", "started")
    work.progress("Verifying a result")
    work.operation("a", "execute", "ended", outcome="denied")
    snap = await dispatch(host, observer, "execution.get", params)
    assert snap["cursor"] == 5 and snap["state"] == "active"
    assert snap["observations"] == ["operations", "progress"]
    assert snap["progress"] == {"text": "Verifying a result"}
    assert snap["open_operations"] == [{"operation_id": "b", "kind": "execute", "phase": "started"}]
    snap["open_operations"][0]["kind"] = "mutated"
    assert work.observation_snapshot()["open_operations"][0]["kind"] == "execute"
    limited = await dispatch(host, status, "execution.get", params)
    assert not {"progress", "open_operations", "operations_truncated"}.intersection(limited)
    with pytest.raises(RpcError) as gap:
        await dispatch(host, observer, "events.read", params)
    assert gap.value.code == GAP
    work.finish()
    tail = await dispatch(host, observer, "events.read", dict(params, after=snap["cursor"]))
    assert tail["closed"] and [e["type"] for e in tail["items"]] == ["execution.ended"]
    # An execution can end without a confirmed result for every tool.
    assert work.observation_snapshot()["open_operations"][0]["operation_id"] == "b"


def test_partial_stages_and_invalid_or_duplicate_transitions_are_atomic():
    host = Authority()
    with pytest.raises(ValueError):
        host.start(observations=("unknown",))
    basic = host.start()
    with pytest.raises(ValueError):
        basic.progress("private")
    with pytest.raises(ValueError):
        basic.operation("x", "read", "started")
    work = host.start(observations=("operations", "progress"))
    work.operation("x", "search", "requested")
    work.operation("x", "search", "started")
    work.operation("y", "other", "ended", outcome="unknown")
    snapshot = work.observation_snapshot()
    for illegal in [
        lambda: work.operation("x", "search", "requested"),
        lambda: work.operation("x", "search", "started"),
        lambda: work.operation("x", "read", "ended", outcome="failed"),
        lambda: work.operation("x", "search", "ended", outcome="ok"),
        lambda: work.operation("x", "search", "ended", outcome="failed", artifact="missing"),
        lambda: work.operation("y", "other", "started"),
        lambda: work.operation("z", "other", "started", outcome="denied"),
        lambda: work.emit("operation.ended", {}),
        lambda: work.emit("progress.updated", {}),
        lambda: work.progress("x" + "\x01" * 2047),
        lambda: work.progress("人" * 683),
    ]:
        with pytest.raises(ValueError):
            illegal()
        assert work.cursor == 4 and work.observation_snapshot() == snapshot
    work.publish("proof", "Selected evidence")
    work.operation("x", "search", "ended", outcome="succeeded", artifact="proof")
    assert work.events[-1]["data"]["artifact"] == "proof"
    assert not work.observation_snapshot()["open_operations"]


def test_snapshot_truncation_and_recovery():
    work = Authority().start(observations=("operations",))
    for i in range(65):
        work.operation(str(i), "read", "requested")
    assert len(work.observation_snapshot()["open_operations"]) == 64
    assert work.observation_snapshot()["operations_truncated"]
    work.operation("0", "read", "ended", outcome="cancelled")
    assert not work.observation_snapshot()["operations_truncated"]


async def test_pending_input_wakes_only_its_recipient_with_pagination():
    host = Authority()
    work = host.start()
    reader = Grant({"respond.input"}, subject="target")

    async def page(**args):
        return (
            await dispatch(host, reader, "requests.list", dict(target=work.ref.wire(), **args))
        )["items"]

    waiting = asyncio.create_task(page(wait_ms=1000))
    await asyncio.sleep(0)
    hidden = work.invite("private", recipient="someone", handler=asyncio.sleep)
    await asyncio.sleep(0)
    assert not waiting.done()
    ids = [work.invite("Question", recipient="target", handler=asyncio.sleep) for _ in range(18)]
    first = await waiting
    assert [v["id"] for v in first] == ids[:16]
    assert [v["id"] for v in await page(after=ids[15])] == ids[16:]
    assert work.cursor == 1
    for key in [hidden, str(uuid4())]:
        with pytest.raises(RpcError) as stale:
            await page(after=key)
        assert stale.value.code == STALE
    work.finish()
    assert not await page(wait_ms=1000)


async def test_blocking_approval_cannot_be_lost_ahead_of_an_input_anchor():
    host = Authority()
    work = host.start()
    g = Grant({"respond.input", "respond.approval"})
    key = work.invite("Question", recipient=g.subject, handler=asyncio.sleep)
    params = {"target": work.ref.wire()}
    waiter = asyncio.create_task(
        dispatch(host, g, "requests.list", dict(params, after=key, wait_ms=2000))
    )
    await asyncio.sleep(0)
    approval = asyncio.create_task(work.ask("approval", "Permit?", timeout=3))
    try:
        with pytest.raises(RpcError) as err:
            await asyncio.wait_for(waiter, 1)
        assert err.value.code == STALE
        current = (await dispatch(host, g, "requests.list", params))["items"]
        assert [x["blocking"] for x in current] == [True, False]
        work.respond(current[0]["id"], g.subject, False)
        assert await approval is False
    finally:
        approval.cancel()
        await asyncio.gather(approval, return_exceptions=True)
