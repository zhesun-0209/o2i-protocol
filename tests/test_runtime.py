"""State transitions, authority scoping and replay safety."""

import asyncio
from uuid import uuid4

import pytest

from o2i import Authority, Grant, Ref, RpcError
from o2i.protocol import dispatch
from o2i.runtime import CONFLICT, DENIED, GAP, STALE, UNSUPPORTED


def uid():
    return str(uuid4())


async def invoke(auth, grant, method, ref, **params):
    return await dispatch(auth, grant, method, {"target": ref.wire(), **params})


async def fails(code, awaitable):
    with pytest.raises(RpcError) as error:
        await awaitable
    assert error.value.code == code


def test_identity():
    a, b = Authority(), Authority()
    agent = a.agent("Developer", id="one")
    other = a.agent("Reviewer")
    ctx = a.context("A shared thread", id="one")
    first, second = a.start(agent, ctx, id="one"), a.start(other, ctx)
    assert len({agent, ctx, first.ref, b.agent("Developer", id="one")}) == 4
    assert a.members[ctx] == [first.ref, second.ref]
    assert Ref.parse(second.ref.wire()) == second.ref
    with pytest.raises(ValueError):
        b.start(agent)
    with pytest.raises(ValueError):
        a.start(context=agent)
    with pytest.raises(ValueError):
        a.start(id="latest/turn")
    first.finish("failed")
    first.finish("failed")
    with pytest.raises(RuntimeError):
        first.finish("completed")
    with pytest.raises(ValueError):
        a.start(id="one")
    with pytest.raises(RuntimeError):
        first.emit("foo", {})


async def test_filtered_membership_idle_then_parallel():
    a = Authority()
    ctx = a.context("shared")
    hidden = a.start(context=ctx)
    visible = Ref(a.id, "execution", "visible")
    grant = Grant({"context.follow", "observe.status"}, {ctx, visible})
    waiter = asyncio.create_task(invoke(a, grant, "context.follow", ctx, wait_ms=1000))
    await asyncio.sleep(0)
    hidden.finish()
    first = a.start(context=ctx, id=visible.id)
    a.start(context=ctx)
    assert await waiter == {"cursor": 1, "items": [first.ref.wire()]}
    await fails(DENIED, invoke(a, grant, "execution.get", hidden.ref))
    assert "context" not in await invoke(a, grant, "execution.get", first.ref)
    assert (await invoke(a, grant, "context.follow", ctx, after=1, wait_ms=1))["items"] == []


async def test_cursor_retention_and_immutable_published_values():
    a = Authority(retention=2)
    x = a.start()
    g = Grant({"observe.events"})
    data = {"hello": [1]}
    x.emit("visible", data)
    data["hello"].append(2)
    waiter = asyncio.create_task(invoke(a, g, "events.read", x.ref, after=2, wait_ms=500))
    await asyncio.sleep(0)
    x.finish()
    assert (await waiter)["closed"]
    await fails(GAP, invoke(a, g, "events.read", x.ref))
    page = await invoke(a, g, "events.read", x.ref, after=1, limit=1)
    assert page["items"][0]["data"] == {"hello": [1]}
    assert page["cursor"] == 2 and not page["closed"]
    assert (await invoke(a, g, "events.read", x.ref, after=3))["closed"]
    await fails(-32602, invoke(a, g, "events.read", x.ref, after=4))
    await fails(-32602, invoke(a, g, "events.read", x.ref, wait_ms=True))


async def test_in_process_readers_cannot_rewrite_history():
    owner = Authority()
    work = owner.start()
    work.emit("progress", {"steps": [{"n": 1}]})
    work.finish()
    one, two = Grant({"observe.events"}), Grant({"observe.events"})
    page = await invoke(owner, one, "events.read", work.ref)
    page["items"][0]["seq"] = 99
    page["items"][1]["data"]["steps"][0]["n"] = 2
    page["items"][2]["data"]["state"] = "failed"

    for reader in (one, two):
        replay = await invoke(owner, reader, "events.read", work.ref)
        assert replay["closed"] and replay["cursor"] == 3
        assert [event["seq"] for event in replay["items"]] == [1, 2, 3]
        assert replay["items"][1]["data"] == {"steps": [{"n": 1}]}
        assert replay["items"][2]["data"] == {"state": "completed"}


async def test_no_capability_or_permission_inference():
    a = Authority()
    x = a.start()
    x.publish("draft", "text")
    with pytest.raises(ValueError):
        x.publish("draft", "rewrite")
    with pytest.raises(ValueError):
        x.publish("../source", "accidental")
    observer = Grant({"observe.events"})
    await fails(DENIED, invoke(a, observer, "artifacts.read", x.ref, id="draft"))
    await fails(
        DENIED, invoke(a, observer, "intervention.submit", x.ref, id=uid(), mode="interrupt")
    )
    await fails(
        UNSUPPORTED,
        invoke(
            a,
            Grant({"intervene.interrupt"}),
            "intervention.submit",
            x.ref,
            id=uid(),
            mode="interrupt",
        ),
    )
    assert x.state == "active"
    remote_ref = Ref(Authority().id, "execution", x.ref.id)
    await fails(DENIED, invoke(a, observer, "events.read", remote_ref))
    await fails(-32602, invoke(a, observer, "events.read", x.ref, authority=a.id))
    await fails(-32601, invoke(a, observer, "intervention.pause", x.ref))


async def test_strict_steering_order_and_queued_expiry():
    a = Authority()
    started = asyncio.Event()
    done = asyncio.Event()
    calls = []

    async def handle(work, key, mode, text):
        calls.append(text)
        if mode == "steer":
            work.report(key, "acknowledged")
            started.set()
            await done.wait()
        else:
            work.finish("interrupted")
            done.set()

    work = a.start(handler=handle, modes=["steer", "interrupt"])
    first = work.submit("me", uid(), "steer", "first")
    await started.wait()
    second = work.submit("me", uid(), "steer", "second")
    stop = work.submit("me", uid(), "interrupt", None)
    with pytest.raises(RpcError) as duplicate:
        work.submit("me", uid(), "interrupt", None)
    assert duplicate.value.code == CONFLICT
    await asyncio.wait_for(done.wait(), 1)
    await asyncio.sleep(0)
    assert calls == ["first", None]
    assert first.evidence[-1]["stage"] == "unknown"
    assert second.evidence[-1]["stage"] == "stale"
    assert stop.evidence[-1]["stage"] == "interrupted"
    assert work.state == "interrupted"


@pytest.mark.parametrize(
    "case,outcome",
    [
        ("positive", "model_visible"),
        ("late", "stale"),
        ("ack", "unknown"),
        ("lost", "unknown"),
        ("reject", "rejected"),
        ("normal", "stale"),
    ],
)
async def test_what_receipts_prove(case, outcome):
    a = Authority()

    async def handler(x, key, mode, text):
        if case == "lost":
            raise ValueError("never transmit private traces")
        if case == "reject":
            x.report(key, "rejected")
        elif case == "positive":
            x.report(key, "delivered")
            x.report(key, "acknowledged")  # late ACK
            x.report(key, "model_visible")
        else:
            x.report(key, "acknowledged")
        x.finish()

    x = a.start(handler=handler, modes=["steer", "interrupt"])
    g = Grant({"intervene.steer", "intervene.interrupt"})
    key = uid()
    p = {"mode": "interrupt"} if case == "normal" else {"mode": "steer", "text": "hi"}
    receipt = await invoke(a, g, "intervention.submit", x.ref, id=key, **p)
    assert receipt["evidence"][0]["stage"] == "accepted"
    if case == "late":
        x.finish()
    r = await invoke(a, g, "intervention.get", x.ref, id=key, after=1, wait_ms=100)
    assert r["closed"] and r["evidence"][-1]["stage"] == outcome
    assert "private" not in str(r)
    assert r == await invoke(a, g, "intervention.submit", x.ref, id=key, **p)
    await fails(DENIED, invoke(a, Grant(g.scopes), "intervention.get", x.ref, id=key))


async def test_response_capabilities_and_lifecycle():
    a = Authority()
    x = a.start()
    approval = asyncio.create_task(x.ask("approval", "Run tool?"))
    question = asyncio.create_task(x.ask("input", "Format?"))
    await asyncio.sleep(0)
    g, q = Grant({"respond.approval"}), Grant({"respond.input"})
    (item,) = (await invoke(a, g, "requests.list", x.ref))["items"]
    assert item["kind"] == "approval"
    params = {"id": item["id"], "answer": False}
    await fails(DENIED, invoke(a, q, "requests.respond", x.ref, **params))
    await fails(-32602, invoke(a, g, "requests.respond", x.ref, id=item["id"], answer=1))
    assert await invoke(a, g, "requests.respond", x.ref, **params) == {"resolved": True}
    await fails(STALE, invoke(a, g, "requests.respond", x.ref, **params))
    assert await approval is False
    x.finish()
    with pytest.raises(RuntimeError):
        await question
    with pytest.raises(TimeoutError):
        await a.start().ask("input", "Expire?", timeout=0)
