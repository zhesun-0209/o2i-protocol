"""Agent mail and execution-scoped input have separate authorization and evidence."""

import asyncio
import tempfile
from dataclasses import replace
from uuid import uuid4

import pytest

from o2i import Authority, Grant, LocalDirectory, RpcError, connect_local, new_token, serve_local
from o2i.adapters import CodexTurn
from o2i.protocol import dispatch
from o2i.runtime import CONFLICT, DENIED, LIMIT, STALE, UNSUPPORTED


def uid():
    return str(uuid4())


async def test_duplex_mail_and_reconnect_do_not_inject_or_start_work():
    left, right = Authority(), Authority()
    agent, reviewer = left.agent("Writer"), right.agent("Reviewer")
    ctx = left.context("Review")
    inbox = left.inbox(agent, context=ctx)
    reverse_inbox = right.inbox(reviewer)
    work = left.start(agent, ctx)
    grant = Grant({"message.send"}, {agent, ctx})
    reverse = Grant({"message.send", "message.send_unscoped"}, {reviewer})
    token, key = new_token(), uid()
    with tempfile.TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            asyncio.timeout(4),
            serve_local(left, {token: grant}, directory=directory) as service,
        ):
            async with connect_local(
                right, left.id, token, directory=directory, reverse=reverse
            ) as to_left:
                (to_right,) = service.links
                first, second, ack, _ = await asyncio.gather(
                    inbox.receive(),
                    reverse_inbox.receive(),
                    to_left.send_message(agent, "hello", id=key, context=ctx),
                    to_right.send_message(reviewer, "world", id=key),
                )
                assert ack == {"id": key, "target": agent.wire(), "accepted": True}
                assert (first.subject, first.text) == (grant.subject, "hello")
                assert (second.subject, second.text) == (reverse.subject, "world")
                assert "hello" not in repr(first)
                with pytest.raises(RpcError) as forbidden:
                    await to_left.steer(work.ref, "hello")
                assert forbidden.value.code == DENIED
            # Retry with the same principal after losing the original RPC response.
            async with connect_local(right, left.id, token, directory=directory) as again:
                assert await again.send_message(agent, "hello", id=key, context=ctx) == ack
                await again.send_message(agent, "next", id=uid(), context=ctx)
                assert (await inbox.receive()).text == "next"
    assert [item.text for item in inbox.items] == ["hello", "next"]
    assert not right.executions and not work.receipts and not work.pending and work.cursor == 1


async def test_scope_and_private_partition_checks():
    host = Authority()
    agent, ctx = host.agent("R"), host.context("C")
    frame = {"target": agent.wire(), "id": uid(), "text": "private", "context": ctx.wire()}
    scoped = Grant({"message.send"}, {agent, ctx})
    all_mail = Grant({"message.send", "message.send_unscoped"})

    async def reject(grant, body, code=DENIED):
        with pytest.raises(RpcError) as exc:
            await dispatch(host, grant, "messages.send", body)
        assert exc.value.code == code

    await reject(scoped, frame)  # The host must opt in for this exact pair.
    box, unscoped = host.inbox(agent, context=ctx), host.inbox(agent)
    assert host.inbox(agent, context=ctx) is box
    for grant in (Grant(), Grant({"message.send"}, {agent}), Grant({"message.send"}, {ctx})):
        await reject(grant, frame)
    bare = {k: v for k, v in frame.items() if k != "context"}
    await reject(scoped, bare)
    await reject(Grant({"message.send_unscoped"}), bare)
    await reject(all_mail, dict(frame, context=Authority().context("C").wire()))
    await reject(all_mail, dict(frame, target=Authority().agent("R").wire()))
    for invalid in (
        {"text": ""},
        {"text": "水" * 3000},
        {"id": "invalid"},
        {"sender": "fake"},
        {"execution": host.start(agent, ctx).ref.wire()},
        {"context": None},
    ):
        await reject(all_mail, {**frame, **invalid}, -32602)
    for method in ("messages.read", "messages.forward"):
        with pytest.raises(RpcError) as exc:
            await dispatch(host, all_mail, method, frame)
        assert exc.value.code == -32601
    assert not box.items and not unscoped.items


async def test_deduplication_across_contexts_and_limits():
    host = Authority()
    agent = host.agent("R")
    a, b = (host.inbox(agent, context=host.context(label)) for label in ("A", "B"))
    first, other = Grant({"message.send"}), Grant({"message.send"})
    key = uid()
    ack = a.accept(first, key, "hello")
    a.accept(other, key, "hello")
    assert len(a.items) == 2 and a.items[0].subject != a.items[1].subject
    for box, text in ((a, "changed"), (b, "hello")):
        with pytest.raises(RpcError) as exc:
            box.accept(first, key, text)
        assert exc.value.code == CONFLICT
    assert not b.items
    for _ in range(1022):
        a.accept(first, uid(), "more")
    with pytest.raises(RpcError) as exc:
        a.accept(first, uid(), "full")
    assert exc.value.code == LIMIT
    assert a.accept(first, key, "hello") == ack


async def test_forward_requires_original_and_current_grants_and_exact_partition():
    host = Authority()
    agent, other = host.agent("R"), host.agent("Teammate")
    ctx = host.context("C")
    box, private = host.inbox(agent, context=ctx), host.inbox(agent)
    work = host.start(agent, ctx)
    sender = Grant({"message.send", "message.send_unscoped", "intervene.steer"})
    mail_only = replace(sender, scopes={"message.send"})
    limited = replace(sender, resources={agent, ctx})
    for granted in (sender, mail_only, limited):
        box.accept(granted, uid(), "hello")
    private.accept(sender, uid(), "private")
    message, no_steer, no_target = box.items
    # A retry with more authority cannot upgrade the original admission.
    box.accept(sender, no_steer.id, no_steer.text)
    for msg, target, grant in (
        (message, work, Grant(sender.scopes)),
        (message, work, mail_only),
        (message, work, limited),
        (message, work, replace(sender, scopes={"intervene.steer"})),
        (no_steer, work, sender),
        (no_target, work, sender),
        (replace(message, text="edited"), work, sender),
        (message, host.start(other, ctx), sender),
        (message, host.start(agent, host.context("D")), sender),
    ):
        with pytest.raises(RpcError) as exc:
            box.forward(msg, target, grant)
        assert exc.value.code == DENIED
    with pytest.raises(RpcError) as exc:
        private.forward(private.items[0], work, sender)
    assert exc.value.code == DENIED
    with pytest.raises(RpcError) as exc:
        box.forward(message, work, sender)
    assert exc.value.code == UNSUPPORTED
    assert not work.receipts


async def test_message_acceptance_is_independent_of_native_delivery():
    host = Authority()
    agent = host.agent("Reviewer")
    box = host.inbox(agent)
    sender = Grant({"message.send", "message.send_unscoped", "intervene.steer"})
    calls = []

    async def rpc(method, params):
        calls.append((method, params))
        return {"turnId": "t"}

    turn = CodexTurn(host, agent=agent, thread_id="thread", turn_id="t", rpc=rpc)
    key = uid()
    ack = box.accept(sender, key, "review")
    message = await box.receive()
    assert not calls and not turn.execution.receipts
    receipt = box.forward(message, turn.execution, sender)
    await asyncio.sleep(0)
    (call,) = calls
    method, params = call
    assert method == "turn/steer" and params["expectedTurnId"] == "t"
    assert receipt.evidence[-1]["stage"] == "acknowledged"
    echo = {"type": "userMessage", "clientId": params["clientUserMessageId"]}
    turn.notify("item/completed", {"threadId": "thread", "turnId": "t", "item": echo})
    assert receipt.evidence[-1]["stage"] == "delivered"
    assert (
        ack
        == box.accept(sender, key, "review")
        == {"target": agent.wire(), "id": key, "accepted": True}
    )
    assert box.forward(message, turn.execution, sender) is receipt
    await asyncio.sleep(0)
    assert len(calls) == 1
    turn.execution.finish()


@pytest.mark.parametrize("case", ["race", "already-ended", "ends-before-dispatch", "unknown"])
async def test_one_message_cannot_steer_two_executions(case):
    host = Authority()
    agent, ctx = host.agent("Reviewer"), host.context("C")
    box = host.inbox(agent, context=ctx)
    calls = []

    async def apply(work, key, mode, text):
        calls.append((work, key, mode, text))
        if case == "unknown":
            raise TimeoutError
        work.report(key, "acknowledged")
        work.report(key, "delivered")

    one, two = (host.start(agent, ctx, handler=apply, modes=["steer"]) for _ in range(2))
    sender = Grant({"message.send", "intervene.steer"}, {agent, ctx, one.ref, two.ref})
    key = uid()
    box.accept(sender, key, "check")
    message = await box.receive()

    # A denied route cannot reserve the message for that execution.
    with pytest.raises(RpcError) as exc:
        box.forward(message, two, replace(sender, resources={agent, ctx, one.ref}))
    assert exc.value.code == DENIED

    async def choose(work):
        return box.forward(message, work, sender)

    if case == "already-ended":
        one.finish()
        with pytest.raises(RpcError) as exc:
            box.forward(message, one, sender)
        assert exc.value.code == STALE
    elif case == "race":
        receipt, conflict = await asyncio.gather(choose(one), choose(two), return_exceptions=True)
        assert isinstance(conflict, RpcError) and conflict.code == CONFLICT
    else:
        receipt = box.forward(message, one, sender)
        if case == "ends-before-dispatch":
            one.finish()
    await asyncio.sleep(0)
    with pytest.raises(RpcError) as exc:
        box.forward(message, two, sender)
    assert exc.value.code == CONFLICT
    if case != "already-ended":
        assert box.forward(message, one, sender) is receipt
        assert receipt.id != key and receipt.subject == sender.subject
        assert (
            receipt.evidence[-1]["stage"]
            == {
                "race": "delivered",
                "ends-before-dispatch": "stale",
                "unknown": "unknown",
            }[case]
        )
    await asyncio.sleep(0)
    assert not two.receipts
    if case in ("race", "unknown"):
        assert calls == [(one, receipt.id, "steer", "check")]
    else:
        assert not calls
    one.finish()
    two.finish()
