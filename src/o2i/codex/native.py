"""A private client of the local Codex app-server. No terminal or transcript access."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import uuid4


class NativeError(RuntimeError):
    """Keep upstream error bodies, which can contain private data, local."""


class Refused(NativeError):
    """The server explicitly rejected a native request."""


async def daemon_socket() -> Path:
    """Ask the CLI which daemon is running. Never start, enable or update one."""
    proc = await asyncio.create_subprocess_exec(
        "codex",
        "app-server",
        "daemon",
        "version",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=_environment(),
    )
    try:
        async with asyncio.timeout(8):
            raw, _ = await proc.communicate()
        info = json.loads(raw)
        if proc.returncode or info.get("status") != "running":
            raise NativeError("No running Codex daemon. Check the CLI or pass --socket.")
        return Path(info["socketPath"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise NativeError("Cannot locate the Codex daemon. Pass --socket explicitly.") from None
    finally:
        await _stop(proc)


def _environment():
    return {k: v for k, v in os.environ.items() if not k.startswith("O2I_")}


async def _stop(proc):
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()


class AppServer:
    """One socket, one reader. A notification callback never waits for another RPC."""

    def __init__(self, ws):
        self._ws = ws
        self._pending = {}
        self.notify = None
        self.on_loss = None
        self.failure = None
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self._ws:
                packet = json.loads(raw)
                if "method" in packet:
                    # Server requests belong to the original client, including approvals.
                    if "id" not in packet and self.notify is not None:
                        self.notify(packet["method"], packet.get("params", {}))
                    continue
                future = self._pending.get(packet["id"])
                if future is not None and not future.done():
                    future.set_result(packet)
        except Exception as exc:
            # A malformed frame or broken transport invalidates this subscription.
            self.failure = type(exc).__name__
        finally:
            for pending in self._pending.values():
                if not pending.done():
                    reason = f" ({self.failure})" if self.failure else ""
                    pending.set_exception(NativeError(f"Codex connection lost{reason}"))
            if self.on_loss is not None:
                self.on_loss()

    async def rpc(self, method: str, params: dict) -> dict:
        if self._reader.done():
            raise NativeError("Codex connection closed")
        key = str(uuid4())
        future = self._pending[key] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(10):
                await self._ws.send(json.dumps(dict(id=key, method=method, params=params)))
                frame = await future
            if "error" in frame:
                raise Refused(f"Codex refused {method}")
            if not isinstance(frame.get("result"), dict):
                raise NativeError("Malformed Codex response")
            return frame["result"]
        finally:
            self._pending.pop(key)
            if future.done() and not future.cancelled():
                future.exception()

    async def loaded(self):
        cursor = None
        seen = set()
        while True:
            page = await self.rpc("thread/loaded/list", {"cursor": cursor})
            for thread in page["data"]:
                yield thread
            cursor = page.get("nextCursor")
            if not cursor:
                break
            if cursor in seen:
                raise NativeError("Codex repeated a discovery cursor")
            seen.add(cursor)

    async def describe(self, thread_id):
        row = (await self.rpc("thread/read", {"threadId": thread_id}))["thread"]
        if row["id"] != thread_id:
            raise NativeError("Unexpected thread identity")
        if row.get("ephemeral") is not False or row["status"]["type"] not in ("active", "idle"):
            return None
        return {"thread": thread_id, "status": row["status"]["type"], "cwd": row.get("cwd")}

    async def current(self, thread_id):
        page = await self.rpc(
            "thread/turns/list",
            {
                "threadId": thread_id,
                "itemsView": "notLoaded",
                "sortDirection": "desc",
                "limit": 1,
            },
        )
        turns = page["data"]
        if turns and turns[0]["status"] == "inProgress":
            return turns[0]["id"]
        return None


@asynccontextmanager
async def connect(socket_path=None):
    """Use the native HTTP Upgrade over a trusted local Unix socket."""
    try:
        from websockets.asyncio.client import unix_connect
        from websockets.exceptions import WebSocketException
    except ImportError:
        raise NativeError("Install o2i-protocol[codex] to connect to Codex.") from None

    path = Path(socket_path) if socket_path else await daemon_socket()
    info = path.stat()
    if not path.is_absolute() or not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
        raise NativeError("Expected an absolute, same-user Codex socket")
    try:
        async with unix_connect(
            str(path), open_timeout=5, close_timeout=1, max_size=16 << 20, compression=None
        ) as ws:
            client = AppServer(ws)
            try:
                await client.rpc("initialize", {"clientInfo": {"name": "o2i", "version": "0.3"}})
                await ws.send(json.dumps({"method": "initialized"}))
                yield client
            finally:
                client._reader.cancel()
                await asyncio.gather(client._reader, return_exceptions=True)
    except WebSocketException:
        raise NativeError("Lost the native Codex WebSocket") from None


@asynccontextmanager
async def launched(path: Path, cwd: Path):
    """Own only this optional private child. Never signal a shared daemon."""
    proc = await asyncio.create_subprocess_exec(
        "codex",
        "app-server",
        "--listen",
        f"unix://{path}",
        cwd=cwd,
        env=_environment(),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(10):
            while not path.is_socket():
                if proc.returncode is not None:
                    raise NativeError("Codex app-server did not start")
                await asyncio.sleep(0.04)
        async with connect(path) as client:
            yield client
    finally:
        await _stop(proc)
