"""Public API on actual sockets and across a subprocess boundary."""

import asyncio
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest

from o2i import (
    Authority,
    Grant,
    LocalDirectory,
    RpcError,
    connect_local,
    new_token,
    serve_local,
)
from o2i.protocol import dispatch


@pytest.fixture
def directory():
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        yield LocalDirectory(folder)


async def test_both_peers_have_their_own_permissions(directory):
    a, b = Authority(), Authority()
    context = a.context("ongoing")
    work = a.start(context=context)
    work.publish("out", "hello")
    bwork = b.start()
    token = new_token()
    access = Grant({"context.follow", "discover", "observe.artifacts", "observe.events"})
    async with (
        serve_local(a, {token: access}, directory=directory) as server,
        connect_local(
            b, a.id, token, directory=directory, reverse=Grant({"observe.status"})
        ) as link,
    ):
        (reverse,) = server.links
        assert reverse.subject == access.subject
        stream = link.follow(context)
        assert await anext(stream) == work.ref
        following = asyncio.create_task(anext(stream))
        full = link.events(work.ref)
        assert (await anext(full))["seq"] == 1
        reading = asyncio.create_task(anext(full))
        assert (await reverse.status(bwork.ref))["state"] == "active"
        with pytest.raises(RpcError):
            await reverse.resources("execution")
        work.finish()
        assert (await reading)["type"] == "execution.ended"
        assert await anext(full, None) is None
        assert await link.artifacts(work.ref) == ["out"]
        assert await link.artifact(work.ref, "out") == "hello"
        second = a.start(context=context)
        assert await following == second.ref
        await stream.aclose()
        assert len(await link.resources("execution")) == 2
        with pytest.raises(RpcError):
            await link.status(work.ref)
    assert directory.discover() == []
    assert not directory.socket_path(a.id).exists()


async def test_wrong_token_default_reverse_denied_and_socket_preserved(directory):
    a, b = Authority(), Authority()
    b.start()
    token = new_token()
    async with serve_local(a, {token: Grant()}, directory=directory) as server:
        with pytest.raises(RpcError):
            async with connect_local(b, a.id, new_token(), directory=directory):
                pytest.fail("access without correct token")
        with pytest.raises(OSError):
            async with serve_local(a, {token: Grant()}, directory=directory):
                pytest.fail("collision")
        async with connect_local(b, a.id, token, directory=directory):
            (link,) = server.links
            with pytest.raises(RpcError):
                await link.resources("execution")
    assert not list(directory.path.iterdir())


async def test_event_payloads_fit_both_in_process_and_remote_pages(directory):
    owner = Authority()
    work = owner.start()
    token, grant = new_token(), Grant({"observe.events"})
    nested = "leaf"
    for _ in range(60):
        nested = {"child": nested}
    # The RPC result, items array, event and data occupy four levels.
    with pytest.raises(ValueError):
        work.emit("too_deep", {"child": nested})
    with pytest.raises(TypeError):
        work.emit("coerced_keys", {"child": {1: "a", "1": "b"}})
    assert work.cursor == 1
    work.emit("at_limit", nested)
    work.finish()
    async with (
        serve_local(owner, {token: grant}, directory=directory),
        connect_local(Authority(), owner.id, token, directory=directory) as remote,
    ):
        local = await dispatch(owner, grant, "events.read", {"target": work.ref.wire()})
        assert await remote.read(work.ref) == local
        assert local["items"][1]["data"] == nested


async def test_idempotent_steer_survives_disconnect_and_no_rollover(directory):
    a, b = Authority(), Authority()
    calls = []
    finish = asyncio.Event()

    async def handler(x, key, mode, text):
        calls.append(text)
        await finish.wait()
        x.report(key, "delivered")
        x.finish()

    ctx = a.context("thread")
    work = a.start(context=ctx, modes=["steer"], handler=handler)
    token = new_token()
    key = str(uuid4())
    async with serve_local(a, {token: Grant({"intervene.steer"})}, directory=directory):
        async with connect_local(b, a.id, token, directory=directory) as remote:
            await remote.steer(work.ref, "edit", id=key)
        finish.set()
        async with connect_local(b, a.id, token, directory=directory) as remote:
            assert (await remote.wait_receipt(work.ref, key))["closed"]
            successor = a.start(context=ctx, modes=["steer"], handler=handler)
            duplicate = await remote.steer(work.ref, "edit", id=key)
            assert duplicate["evidence"][-1]["stage"] == "delivered"
            with pytest.raises(RpcError) as exc:
                await remote.steer(work.ref, "different", id=key)
            assert exc.value.code == -32004
            with pytest.raises(RpcError) as exc:
                await remote.steer(work.ref, "edit")
            assert exc.value.code == -32002
            assert successor.state == "active" and calls == ["edit"]


@pytest.mark.parametrize("interrupt", [False, True])
async def test_reconnect_with_mixed_input_in_flight(directory, interrupt):
    owner, reader = Authority(), Authority()
    grant = Grant({"respond.input", "intervene.steer", "intervene.interrupt"})
    token = new_token()
    started, release = asyncio.Event(), asyncio.Event()
    seen = []

    async def handle(work, key, mode, text):
        seen.append((mode, text))
        if mode == "interrupt":
            work.finish("interrupted")
            return
        if text == "first":
            started.set()
            await release.wait()
        if work.state == "active":
            work.report(key, "delivered")
            if text == "last":
                work.finish()

    context = owner.context("thread")
    work = owner.start(context=context, handler=handle, modes=["steer", "interrupt"])
    first, last = [
        work.invite(prompt, recipient=grant.subject, handler=handle) for prompt in ("A?", "B?")
    ]
    async with (
        asyncio.timeout(5),
        serve_local(owner, {token: grant}, directory=directory),
    ):
        async with connect_local(reader, owner.id, token, directory=directory) as peer:
            await peer.respond(work.ref, first, "first")
            await started.wait()
            steer = await peer.steer(work.ref, "middle")
            await peer.respond(work.ref, last, "last")
        async with connect_local(reader, owner.id, token, directory=directory) as peer:
            assert seen == [("response", "first")]
            assert not (await peer.response_receipt(work.ref, last))["closed"]
            if interrupt:
                stop = await peer.interrupt(work.ref)
                ended = await peer.wait_receipt(work.ref, stop["id"])
                assert ended["evidence"][-1]["stage"] == "interrupted"
            release.set()
            middle = await peer.wait_receipt(work.ref, steer["id"])
            receipts = [
                await peer.response_receipt(work.ref, first),
                middle,
                await peer.response_receipt(work.ref, last),
            ]
            assert all(r["closed"] and r["execution"] == work.ref.wire() for r in receipts)
            stages = [r["evidence"][-1]["stage"] for r in receipts]
            if interrupt:
                assert stages == ["unknown", "stale", "stale"]
                assert seen == [("response", "first"), ("interrupt", None)]
            else:
                assert stages == ["delivered"] * 3
                assert seen == [("response", "first"), ("steer", "middle"), ("response", "last")]


async def test_two_process_demo():
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "o2i", "demo", env=env, stdout=asyncio.subprocess.PIPE
    )
    out, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
    assert proc.returncode == 0
    assert "Temperature: 20°C" in out.decode() and "stale · E2 still active" in out.decode()
    assert "accepted → interrupted" in out.decode()
