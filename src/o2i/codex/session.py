"""Connect at session scope, authorize each operation on one execution."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from ..adapters.codex import RPC, CodexTurn
from ..connection import serve_local
from ..model import string
from ..runtime import Authority
from . import native
from .native import NativeError

_EVENTS = {
    "turn/started",
    "turn/completed",
    "item/started",
    "item/completed",
    "thread/closed",
    "thread/status/changed",
}


class Codex:
    """One binding owns one O2I namespace. Multiple bindings may share a process."""

    def __init__(self, thread_id: str, rpc: RPC | None, *, only=None):
        self._thread = string(thread_id, 256)
        self._only = only
        self._rpc = rpc
        self._managed = None
        self._starting = False
        self._closed = asyncio.Event()
        self._lost = False
        self._seen = set()
        self.turn: CodexTurn | None = None
        self.authority = Authority()
        self.agent = self.authority.agent("Codex")
        self.context = self.authority.context("Codex session")
        self.inbox = self.authority.inbox(self.agent, context=self.context)

    @staticmethod
    async def sessions(*, socket=None) -> list[dict]:
        """Loaded, non-ephemeral threads only. Never return prompts or saved transcripts."""
        async with native.connect(socket) as client:
            rows = []
            async for key in client.loaded():
                try:
                    row = await client.describe(key)
                except native.Refused:
                    # A thread may disappear between inventory and metadata reads.
                    continue
                if row:
                    rows.append(row)
            return rows

    @classmethod
    def bind(cls, thread_id: str, *, turn_id: str | None = None, rpc: RPC | None = None):
        """The host remains the sole reader. Feed notify() and call detach() on exit."""
        session = cls(thread_id, rpc)
        if turn_id is not None:
            session._begin(turn_id)
        return session

    @classmethod
    @asynccontextmanager
    async def attach(cls, thread_id: str, *, socket=None, current_turn=False, control=False):
        """Subscribe to an existing, loaded thread. Do not start a turn or answer requests."""
        string(thread_id, 256)
        async with native.connect(socket) as client:
            loaded = {key async for key in client.loaded()}
            info = await client.describe(thread_id) if thread_id in loaded else None
            if not info:
                raise NativeError("Select a loaded, non-ephemeral thread from o2i sessions")
            pinned = (
                await client.current(thread_id)
                if current_turn and info["status"] == "active"
                else None
            )
            if current_turn and not pinned:
                raise NativeError("No active turn to pin")
            session = cls(thread_id, client.rpc if control else None, only=pinned)
            buffered = []

            def buffer(method, params):
                if method in _EVENTS and params.get("threadId") == thread_id:
                    if len(buffered) >= 1024:
                        raise NativeError("Subscription buffer full")
                    buffered.append((method, params))

            client.notify = buffer
            client.on_loss = session._disconnect
            try:
                try:
                    result = await client.rpc(
                        "thread/resume", {"threadId": thread_id, "excludeTurns": True}
                    )
                except native.Refused:
                    raise NativeError(
                        "Codex refused the subscription. For an empty thread, send its first "
                        "prompt in the original client before attaching."
                    ) from None
                if result["thread"]["id"] != thread_id:
                    raise NativeError("Codex resumed a different thread")
                # Idle threads may not have a persisted first turn yet.
                state = result["thread"]["status"]["type"]
                if state not in {"active", "idle"}:
                    raise NativeError("Codex session is no longer available")
                current = await client.current(thread_id) if state == "active" else None
                if pinned and current != pinned:
                    raise NativeError("Selected turn ended during attach")
                # A turn can start or end during the snapshot. Replay in receive order.
                # No await between reading the buffer and switching to live delivery.
                if current and not any(
                    m == "turn/started" and p["turn"]["id"] == current for m, p in buffered
                ):
                    session._begin(current)
                for method, params in buffered:
                    session.notify(method, params)
                buffered.clear()
                client.notify = session.notify
                if session._lost or (pinned and session.turn is None):
                    raise NativeError("Subscription expired during attach")
                if state == "active" and not current and not session._seen:
                    raise NativeError("No identifiable turn. Check the active thread and retry.")
                yield session
            finally:
                session.detach()
                client.notify = client.on_loss = None
                with suppress(NativeError, OSError, TimeoutError):
                    async with asyncio.timeout(2):
                        await client.rpc("thread/unsubscribe", {"threadId": thread_id})

    @classmethod
    @asynccontextmanager
    async def launch(cls, *, cwd=None, control=False):
        """Run a private, ephemeral, read-only Codex child with no approval delegate."""
        root = Path(cwd or Path.cwd()).resolve()
        with TemporaryDirectory(prefix="o2i-", dir="/tmp") as directory:
            async with native.launched(Path(directory) / "codex.sock", root) as client:
                result = await client.rpc(
                    "thread/start",
                    {
                        "cwd": str(root),
                        "ephemeral": True,
                        "sandbox": "read-only",
                        "approvalPolicy": "never",
                    },
                )
                session = cls(result["thread"]["id"], client.rpc if control else None)
                session._managed = client.rpc
                client.notify = session.notify
                client.on_loss = session._disconnect
                try:
                    yield session
                finally:
                    session.detach()

    async def start(self, prompt: str):
        """Only the local owner of an explicitly launched child can supply a prompt."""
        if self._managed is None or self.turn is not None or self._starting:
            raise NativeError("Expected an idle managed session")
        self._starting = True
        try:
            result = await self._managed(
                "turn/start",
                {
                    "threadId": self._thread,
                    "input": [{"type": "text", "text": string(prompt, 65536)}],
                },
            )
            if not self._closed.is_set():
                self._begin(result["turn"]["id"])
        finally:
            self._starting = False

    def _begin(self, turn_id):
        string(turn_id, 256)
        if turn_id in self._seen or (self._only and self._only != turn_id):
            return
        if self.turn is not None:
            # A missing completion must not leave a stale active turn on display.
            self._disconnect()
            return
        self._seen.add(turn_id)
        self.turn = CodexTurn(
            self.authority,
            thread_id=self._thread,
            turn_id=turn_id,
            agent=self.agent,
            context=self.context,
            rpc=self._call if self._rpc else None,
        )

    async def _call(self, method, params):
        if self._rpc is None:
            raise NativeError("Detached")
        return await self._rpc(method, params)

    def notify(self, method, params, *, artifact=None):
        """Consume ordered notifications from the selected thread. Ignore server requests."""
        if self._closed.is_set() or method not in _EVENTS or params.get("threadId") != self._thread:
            return
        if method == "thread/closed" or (
            method == "thread/status/changed" and params["status"]["type"] == "notLoaded"
        ):
            self._disconnect()
        elif method == "turn/started":
            self._begin(params["turn"]["id"])
        elif self.turn:
            self.turn.notify(method, params, artifact=artifact)
            if self.turn.execution.state != "active":
                self.turn = None

    def _disconnect(self):
        if not self._closed.is_set():
            self._lost = True
            self.detach()

    def detach(self):
        """Revoke forwarding immediately. Disconnection is not a terminal observation."""
        self._closed.set()
        self._rpc = self._managed = None
        if self.turn:
            self.turn.detach()
            self.turn = None

    async def wait_closed(self):
        await self._closed.wait()
        if self._lost:
            raise NativeError("Codex connection lost. Reattach explicitly to the loaded thread.")

    async def serve(self, grants, *, directory=None, ready=None):
        """Serve this binding until detached or cancelled. Tokens belong to this host."""
        if self._closed.is_set():
            raise NativeError("Detached")
        async with serve_local(
            self.authority, grants, directory=directory, label="Codex"
        ) as listener:
            if ready:
                ready(listener)
            await self.wait_closed()
