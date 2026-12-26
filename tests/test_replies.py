"""Adversarial ordering for nonblocking replies on two independent hosts."""

import asyncio
import tempfile

import pytest

from o2i import Authority, Grant, LocalDirectory, RpcError, connect_local, new_token, serve_local
from o2i.protocol import dispatch
from o2i.runtime import CONFLICT, DENIED, STALE


async def test_both_directions_progress_while_approval_waits():
    left, right = Authority(), Authority()
    one, two = left.start(), right.start()
    forward = Grant({"respond.input", "respond.approval", "observe.events"})
    reverse = Grant({"respond.input"})
    seen = []

    async def apply(work, key, mode, text):
        assert mode == "response"
        seen.append(text)
        work.report(key, "delivered")

    token = new_token()
    with tempfile.TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            asyncio.timeout(4),
            serve_local(left, {token: forward}, directory=directory) as service,
            connect_local(right, left.id, token, directory=directory, reverse=reverse) as to_left,
        ):
            (to_right,) = service.links
            protected = asyncio.create_task(one.ask("approval", "Publish?"))
            await asyncio.sleep(0)
            first = one.invite("Units?", recipient=forward.subject, handler=apply)
            other = two.invite("Format?", recipient=reverse.subject, handler=apply)
            one.emit("progress", {"value": 1})
            assert (await to_left.read(one.ref))["items"][-1]["type"] == "progress"
            assert not protected.done()
            pending = await to_left.requests(one.ref)
            assert [item["blocking"] for item in pending] == [True, False]
            assert (await to_right.requests(two.ref))[0]["id"] == other
            results = await asyncio.gather(
                to_left.respond(one.ref, first, "metric"),
                to_right.respond(two.ref, other, "plain"),
                to_left.respond(one.ref, first, "metric"),
                return_exceptions=True,
            )
            assert sorted(r.code for r in results if isinstance(r, RpcError)) == [STALE]
            assert sum(isinstance(r, dict) and r["resolved"] for r in results) == 2
            assert sorted(seen) == ["metric", "plain"]
            assert not protected.done()
            with pytest.raises(RpcError) as error:
                await to_left.steer(one.ref, "unsolicited")
            assert error.value.code == DENIED
            assert not protected.done()
            await to_left.respond(one.ref, pending[0]["id"], False)
            assert await protected is False
            one.finish()
            assert (await to_left.response_receipt(one.ref, first))["closed"]
            two.finish()
            await to_left.peer.close()
            async with connect_local(right, left.id, token, directory=directory) as link:
                with pytest.raises(RpcError) as error:
                    await link.respond(one.ref, first, "replay")
                assert error.value.code == STALE
                assert (await link.response_receipt(one.ref, first))["mode"] == "response"


async def test_grants_and_request_identity():
    owner = Authority()
    work = owner.start()
    other = owner.start()
    sent = []

    async def handle(work, key, mode, answer):
        sent.append(answer)

    user = Grant({"respond.input"})
    foreign = Grant(user.scopes)
    key = work.invite("Colors?", recipient=user.subject, handler=handle)

    async def respond(grant, ref, text):
        return await dispatch(
            owner, grant, "requests.respond", {"target": ref.wire(), "id": key, "answer": text}
        )

    assert await dispatch(owner, foreign, "requests.list", {"target": work.ref.wire()}) == {
        "items": []
    }
    for grant, ref, answer, code in [
        (user, other.ref, "Red", STALE),
        (foreign, work.ref, "Red", STALE),
        (Grant({"respond.approval"}, subject=user.subject), work.ref, "Red", DENIED),
        (user, work.ref, True, -32602),
        (user, work.ref, "水" * 3000, -32602),
    ]:
        with pytest.raises(RpcError) as exc:
            await respond(grant, ref, answer)
        assert exc.value.code == code
    with pytest.raises(RpcError) as clash:
        work.submit(user.subject, key, "steer", "Red")
    assert clash.value.code == CONFLICT
    result = await respond(user, work.ref, "Red")
    receipt = result["receipt"]
    assert receipt["mode"] == "response" and receipt["id"] == key
    assert receipt["evidence"][0]["stage"] == "accepted"
    await asyncio.sleep(0)
    assert sent == ["Red"]
    for method, grant in [("requests.receipt", foreign), ("intervention.get", user)]:
        with pytest.raises(RpcError) as exc:
            await dispatch(owner, grant, method, {"target": work.ref.wire(), "id": key})
        assert exc.value.code == DENIED
    work.finish()


@pytest.mark.parametrize("state", ["completed", "failed", "interrupted"])
async def test_terminal_race_never_retargets(state):
    owner = Authority()
    group = owner.context("a")
    work = owner.start(context=group)
    called = []

    async def apply(*args):
        called.append(args)

    user = Grant({"respond.input"})
    before, late = (work.invite("Help?", recipient=user.subject, handler=apply) for _ in range(2))
    await dispatch(
        owner, user, "requests.respond", {"target": work.ref.wire(), "id": before, "answer": "Go"}
    )
    work.finish(state)
    successor = owner.start(context=group)
    for target in (work, successor):
        with pytest.raises(RpcError) as exc:
            await dispatch(
                owner,
                user,
                "requests.respond",
                {"target": target.ref.wire(), "id": late, "answer": "Late"},
            )
        assert exc.value.code == STALE
    await asyncio.sleep(0)
    assert not called and not work.pending and successor.state == "active"
    assert work.receipts[before].evidence[-1]["stage"] == "stale"
