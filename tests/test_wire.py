"""Transport conformance over real, unprivileged local byte streams."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager

import pytest

from o2i.wire import MAX_FRAME_BYTES, MAX_IN_FLIGHT, Peer, RpcError


async def echo(method, params):
    return params


async def streams():
    left, right = socket.socketpair()
    return await asyncio.gather(
        asyncio.open_connection(sock=left, limit=MAX_FRAME_BYTES),
        asyncio.open_connection(sock=right, limit=MAX_FRAME_BYTES),
    )


@asynccontextmanager
async def pair(first=echo, second=echo):
    left, right = await streams()
    a, b = Peer(*left, first), Peer(*right, second)
    a.start()
    b.start()
    try:
        async with asyncio.timeout(4):
            yield a, b
    finally:
        await asyncio.gather(a.close(), b.close())


@asynccontextmanager
async def raw(handler=echo, **options):
    left, (reader, writer) = await streams()
    peer = Peer(*left, handler, **options)
    peer.start()
    try:
        async with asyncio.timeout(4):
            yield reader, writer, peer
    finally:
        writer.close()
        await writer.wait_closed()
        await peer.close()


async def test_both_sides_call_back_while_serving_requests():
    async def first(method, params):
        if method == "outer":
            return await a.call("inner", params)
        return {"server": "first", **params}

    async def second(method, params):
        if method == "outer":
            return await b.call("inner", params)
        return {"server": "second", **params}

    async with pair(first, second) as (a, b):
        results = await asyncio.gather(a.call("outer", {"x": "☀\n"}), b.call("outer", {"x": 2}))
        assert results == [
            {"server": "first", "x": "☀\n"},
            {"server": "second", "x": 2},
        ]


async def test_notifications_preserve_order_without_blocking_calls():
    seen, unblock, done = [], asyncio.Event(), asyncio.Event()

    async def handle(method, params):
        if method == "event":
            if params["n"] == 1:
                await unblock.wait()
            seen.append(params["n"])
            if len(seen) == 2:
                done.set()
        return {}

    async with pair(echo, handle) as (a, _):
        await a.notify("event", {"n": 1})
        await a.notify("event", {"n": 2})
        assert await a.call("query", {}) == {}
        assert not seen
        unblock.set()
        await done.wait()
        assert seen == [1, 2]


async def test_error_envelopes_do_not_leak_internal_exceptions():
    async def handle(method, params):
        if method == "unknown":
            raise RpcError(-32601, "Method not found", {"method": method})
        if method == "bug":
            raise RuntimeError("internal details")
        if method == "bad-result":
            return {"value": object()}
        return {"data": "a" * MAX_FRAME_BYTES}

    async with pair(echo, handle) as (a, _):
        with pytest.raises(RpcError) as exc:
            await a.call("unknown", {})
        assert exc.value.code == -32601
        assert exc.value.data == {"method": "unknown"}
        for name in ["bug", "bad-result"]:
            with pytest.raises(RpcError) as exc:
                await a.call(name, {})
            assert exc.value.code == -32603
            assert "internal details" not in str(exc.value)
        with pytest.raises(RpcError) as exc:
            await a.call("big-result", {})
        assert exc.value.code == -32098


async def test_timeout_and_cancellation_do_not_reuse_ids_or_poison_connection():
    async with raw() as (reader, writer, peer):
        for reason in ["timeout", "cancel"]:
            task = asyncio.create_task(
                peer.call("work", {}, timeout=0.05 if reason == "timeout" else None)
            )
            request = json.loads(await reader.readline())
            if reason == "cancel":
                task.cancel()
            with pytest.raises(asyncio.CancelledError if reason == "cancel" else TimeoutError):
                await task
            late = {"jsonrpc": "2.0", "id": request["id"], "result": {"late": True}}
            writer.write(json.dumps(late).encode() + b"\n")
        next_call = asyncio.create_task(peer.call("next", {}))
        new_id = json.loads(await reader.readline())["id"]
        assert new_id != request["id"]
        writer.write(json.dumps({"jsonrpc": "2.0", "id": new_id, "result": {}}).encode() + b"\n")
        assert await next_call == {}


async def test_disconnect_interrupts_pending_calls_and_cleans_up_handlers():
    entered, finished = asyncio.Event(), asyncio.Event()

    async def hold(method, params):
        entered.set()
        try:
            await asyncio.Future()
        finally:
            finished.set()

    async with pair(echo, hold) as (a, b):
        call = asyncio.create_task(a.call("wait", {}))
        await entered.wait()
        await asyncio.gather(b.close(), b.close(), a.wait_closed())
        with pytest.raises(ConnectionError):
            await call
        with pytest.raises(ConnectionError):
            await a.call("after-close", {})
        assert finished.is_set()


async def test_invalid_requests_do_not_execute_and_disabled_notifications_are_ignored():
    seen = []

    async def handle(method, params):
        seen.append(method)
        return {}

    async with raw(handle, allow_notifications=False) as (reader, writer, _):
        writer.write(b'{"jsonrpc":"2.0","method":"notify","params":{}}\n')
        for line, code in [
            (b"\xff", -32700),
            (b"{", -32700),
            (b'{"x":1,"x":2}', -32700),
            (b'{"n":1e999}', -32700),
            (b'{"n":NaN}', -32700),
            (b'{"id":"\\ud800"}', -32700),
            (b"[" * 70 + b"4" + b"]" * 70, -32700),
            (b"[]", -32600),
            (b'{"jsonrpc":"2.0","method":"x","params":{},"id":1}', -32600),
            (b'{"jsonrpc":"2.0","method":"x","params":[],"id":"a"}', -32602),
        ]:
            writer.write(line + b"\n")
            reply = json.loads(await reader.readline())
            assert reply["error"]["code"] == code
            assert reply["id"] == ("a" if code == -32602 else None)
        assert seen == []


async def test_in_flight_limit_rejects_more_work_without_deadlock():
    blocked = asyncio.Event()

    async def hold(method, params):
        await blocked.wait()
        return {}

    async with raw(hold) as (reader, writer, _):
        for index in range(MAX_IN_FLIGHT + 1):
            packet = {"jsonrpc": "2.0", "id": str(index), "method": "wait", "params": {}}
            writer.write(json.dumps(packet).encode() + b"\n")
        reply = json.loads(await reader.readline())
        assert reply["error"]["code"] == -32099
        blocked.set()


async def test_frame_limits_and_malformed_responses():
    async with pair() as (a, _):
        data = {"text": "x" * (MAX_FRAME_BYTES - 100)}
        assert await a.call("large", data) == data
        with pytest.raises(RpcError) as exc:
            await a.call("too-large", {"x": "日" * (MAX_FRAME_BYTES // 2)})
        assert exc.value.code == -32098

    for bad in [
        b"x" * (MAX_FRAME_BYTES + 1) + b"\n",
        b'{"jsonrpc":"2.0","id":"1","result":false}\n',
        b'{"jsonrpc":"2.0","id":"1","result":{},"error":{}}\n',
    ]:
        async with raw() as (reader, writer, peer):
            task = asyncio.create_task(peer.call("test", {}))
            await reader.readline()
            writer.write(bad)
            with pytest.raises(ConnectionError):
                await task
            await peer.wait_closed()


async def test_duplicate_in_flight_id_closes_without_dispatching_again():
    entered, cleaned = asyncio.Event(), asyncio.Event()

    async def hold(method, params):
        assert not entered.is_set()
        entered.set()
        try:
            await asyncio.Future()
        finally:
            await peer.close()
            cleaned.set()

    async with raw(hold) as (_, writer, peer):
        frame = b'{"jsonrpc":"2.0","id":"1","method":"hold","params":{}}\n'
        writer.write(frame)
        await entered.wait()
        writer.write(frame)
        await peer.wait_closed()
        assert cleaned.is_set()


async def test_fragmented_frame_and_out_of_order_replies():
    async with raw() as (reader, writer, peer):
        first = asyncio.create_task(peer.call("one", {}))
        second = asyncio.create_task(peer.call("two", {}))
        requests = [json.loads(await reader.readline()) for _ in range(2)]
        for request in reversed(requests):
            result = {"echo": request["method"]}
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
            line = json.dumps(response).encode() + b"\n"
            writer.write(line[:4])
            await asyncio.sleep(0)
            writer.write(line[4:])
        assert await first == {"echo": "one"}
        assert await second == {"echo": "two"}
