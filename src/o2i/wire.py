"""Bidirectional JSON-RPC over an already connected byte stream."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Awaitable, Callable
from itertools import count

MAX_FRAME_BYTES = 1 << 20
MAX_IN_FLIGHT = 64

Handler = Callable[[str, dict], Awaitable[dict]]


class RpcError(Exception):
    """An explicit protocol error whose message and data are safe to send."""

    def __init__(self, code: int, message: str, data=None):
        if type(code) is not int or not isinstance(message, str):
            raise TypeError("Expected an integer error code and a string message")
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return obj


def _number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def validate_structure(value: object, depth: int = 0) -> None:
    """Exclude lone surrogate escapes, coerced keys and unbounded nesting."""
    if depth > 64:
        raise ValueError("JSON nesting exceeds 64 levels")
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Expected string keys")
            key.encode("utf-8")
            validate_structure(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            validate_structure(item, depth + 1)


def _encode(obj: dict) -> bytes:
    validate_structure(obj)
    payload = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
        "utf-8"
    )
    if len(payload) > MAX_FRAME_BYTES:
        raise RpcError(-32098, "Frame too large")
    return payload + b"\n"


def _error(request_id: str | None, error: RpcError) -> dict:
    detail = {"code": error.code, "message": error.message}
    if error.data is not None:
        detail["data"] = error.data
    return {"jsonrpc": "2.0", "id": request_id, "error": detail}


def _method(value: object) -> bool:
    return isinstance(value, str) and bool(value) and not value.startswith("rpc.")


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 128


class Peer:
    """One stream, with independent inbound and outbound request ID spaces."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        handler: Handler,
        *,
        allow_notifications: bool = True,
    ):
        self._reader = reader
        self._writer = writer
        self._handler = handler
        self._allow_notifications = allow_notifications
        self._ids = count(1)
        self._pending: dict[str, asyncio.Future[dict]] = {}
        self._inbound: set[str] = set()
        self._workers: set[asyncio.Task] = set()
        self._notifications = asyncio.Lock()
        self._writing = asyncio.Lock()
        self._pump: asyncio.Task | None = None
        self._closing: asyncio.Task | None = None
        self._closed = asyncio.Event()

    def start(self) -> None:
        if self._pump is not None or self._closing:
            raise RuntimeError("A peer can be started only once")
        self._pump = asyncio.create_task(self._read_loop())

    async def call(self, method: str, params: dict, *, timeout: float | None = 30.0) -> dict:
        """Timeout or cancellation abandons the reply, without undoing remote work."""
        if len(self._pending) >= MAX_IN_FLIGHT:
            raise RpcError(-32099, "Too many outstanding requests")
        request_id = str(next(self._ids))
        frame = self._request(method, params, id=request_id)
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            async with asyncio.timeout(timeout):
                await self._write(frame)
                return await future
        finally:
            self._pending.pop(request_id, None)
            # EOF can arrive during drain(), before this call awaits its reply.
            if future.done() and not future.cancelled():
                future.exception()

    async def notify(self, method: str, params: dict) -> None:
        if not self._allow_notifications:
            raise ValueError("Notifications disabled")
        await self._write(self._request(method, params))

    def _request(self, method: str, params: dict, **extra) -> bytes:
        if self._closing:
            raise ConnectionError("Peer closed")
        if self._pump is None:
            raise RuntimeError("Call start() first")
        if not _method(method) or not isinstance(params, dict):
            raise ValueError("Expected a method name and an object of parameters")
        return _encode({"jsonrpc": "2.0", "method": method, "params": params, **extra})

    async def _write(self, frame: bytes) -> None:
        async with self._writing:
            if self._closing:
                raise ConnectionError("Peer closed")
            try:
                self._writer.write(frame)
                await self._writer.drain()
            except OSError as exc:
                self._shutdown()
                raise ConnectionError("Stream write failed") from exc

    async def _read_loop(self) -> None:
        try:
            while not self._closing:
                frame = await self._reader.readuntil(b"\n")
                if len(frame) > MAX_FRAME_BYTES + 1:
                    break
                try:
                    packet = json.loads(
                        frame.decode("utf-8"),
                        object_pairs_hook=_pairs,
                        parse_constant=_number,
                        parse_float=_number,
                    )
                    validate_structure(packet)
                except (ValueError, RecursionError):
                    await self._write(_encode(_error(None, RpcError(-32700, "Parse error"))))
                    continue
                if isinstance(packet, dict) and ("result" in packet or "error" in packet):
                    self._receive_reply(packet)
                else:
                    await self._receive_request(packet)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError):
            pass
        finally:
            self._shutdown()

    def _receive_reply(self, packet: dict) -> None:
        # Never answer a broken response with another response.
        key = "error" if "error" in packet else "result"
        request_id = packet.get("id")
        if (
            packet.keys() != {"jsonrpc", "id", key}
            or packet["jsonrpc"] != "2.0"
            or not isinstance(packet[key], dict)
            or not (_valid_id(request_id) or (request_id is None and key == "error"))
        ):
            raise ConnectionError("Invalid reply")
        if key == "error":
            detail = packet[key]
            if (
                type(detail.get("code")) is not int
                or not isinstance(detail.get("message"), str)
                or detail.keys() - {"code", "message", "data"}
            ):
                raise ConnectionError("Invalid error reply")
        future = self._pending.get(request_id)
        if future is None or future.done():
            return  # Late reply to an abandoned request.
        if key == "error":
            future.set_exception(RpcError(detail["code"], detail["message"], detail.get("data")))
        else:
            future.set_result(packet[key])

    async def _receive_request(self, packet: object) -> None:
        if (
            not isinstance(packet, dict)
            or packet.get("jsonrpc") != "2.0"
            or not _method(packet.get("method"))
            or packet.keys() - {"jsonrpc", "id", "method", "params"}
            or ("id" in packet and not _valid_id(packet["id"]))
        ):
            await self._write(_encode(_error(None, RpcError(-32600, "Invalid request"))))
            return
        request_id = packet.get("id")
        params = packet.get("params")
        if request_id is None and not self._allow_notifications:
            return
        if request_id in self._inbound:
            raise ConnectionError("Duplicate in-flight request ID")
        if not isinstance(params, dict):
            if request_id is not None:
                await self._write(_encode(_error(request_id, RpcError(-32602, "Invalid params"))))
            return
        if len(self._workers) >= MAX_IN_FLIGHT:
            if request_id is None:
                raise ConnectionError("Notification queue full")
            await self._write(_encode(_error(request_id, RpcError(-32099, "Peer busy"))))
            return
        if request_id is not None:
            self._inbound.add(request_id)
        # Handlers may await calls on this same peer. Keep the reader available.
        task = asyncio.create_task(self._dispatch(request_id, packet["method"], params))
        self._workers.add(task)
        task.add_done_callback(self._workers.discard)

    async def _dispatch(self, request_id: str | None, method: str, params: dict) -> None:
        try:
            try:
                if request_id is None:
                    async with self._notifications:
                        await self._handler(method, params)
                    return
                result = await self._handler(method, params)
                if not isinstance(result, dict):
                    raise TypeError("Handler result must be an object")
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
            except RpcError as exc:
                response = _error(request_id, exc)
            except Exception:  # noqa: BLE001 - untrusted callers must never see handler details
                response = _error(request_id, RpcError(-32603, "Internal error"))
            if request_id is not None:
                try:
                    frame = _encode(response)
                except RpcError as exc:
                    frame = _encode(_error(request_id, exc))
                except (TypeError, ValueError, RecursionError):
                    frame = _encode(_error(request_id, RpcError(-32603, "Internal error")))
                await self._write(frame)
        except ConnectionError:
            self._shutdown()
        finally:
            if request_id is not None:
                self._inbound.discard(request_id)

    def _shutdown(self) -> None:
        if self._closing:
            return
        self._writer.close()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ConnectionError("Peer disconnected"))
        current = asyncio.current_task()
        tasks = self._workers.copy()
        if self._pump is not None:
            tasks.add(self._pump)
        tasks.discard(current)
        for task in tasks:
            task.cancel()
        self._inbound.clear()
        self._closing = asyncio.create_task(self._finish(tasks))

    async def _finish(self, tasks: set[asyncio.Task]) -> None:
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
            async with asyncio.timeout(2):
                await self._writer.wait_closed()
        except OSError:
            self._writer.transport.abort()
        finally:
            self._closed.set()

    async def wait_closed(self) -> None:
        await self._closed.wait()

    async def close(self) -> None:
        self._shutdown()
        # Cleanup in a cancelled handler may itself close this peer.
        if asyncio.current_task() not in self._workers:
            await self.wait_closed()
