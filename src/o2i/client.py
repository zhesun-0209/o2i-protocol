"""Symmetric operations on an established O2I connection."""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

from .model import Ref
from .wire import Peer, RpcError


class Remote:
    def __init__(self, peer: Peer, authority: str, *, subject: str | None = None):
        self.subject = subject
        self.peer = peer
        self.authority = authority

    async def call(self, method: str, **params) -> dict:
        target = params.get("target")
        if isinstance(target, dict) and target.get("authority") != self.authority:
            raise RpcError(-32001, "Target belongs to another authority")
        return await self.peer.call(method, params)

    async def resources(self, kind: str) -> list[dict]:
        """Read the visible catalog. Use follow() for a continuous membership stream."""
        items = []
        while True:
            page = await self.call("resources.list", kind=kind, after=len(items))
            items.extend(page["items"])
            if len(page["items"]) < 64:
                return items

    async def follow(self, context: Ref, *, after: int = 0) -> AsyncIterator[Ref]:
        """Yield each visible execution, including those created after idle periods."""
        while True:
            page = await self.call(
                "context.follow", target=context.wire(), after=after, wait_ms=15000
            )
            for item in page["items"]:
                yield Ref.parse(item)
            after = page["cursor"]

    async def status(self, execution: Ref) -> dict:
        return await self.call("execution.get", target=execution.wire())

    async def read(self, execution: Ref, *, after=0, limit=64, wait_ms=0) -> dict:
        return await self.call(
            "events.read", target=execution.wire(), after=after, limit=limit, wait_ms=wait_ms
        )

    async def events(self, execution: Ref, *, after=0) -> AsyncIterator[dict]:
        """Cursor is the last yielded seq. A retention gap raises RpcError(-32005)."""
        while True:
            page = await self.read(execution, after=after, wait_ms=15000)
            for item in page["items"]:
                yield item
            if page["closed"]:
                return
            after = page["cursor"]

    async def steer(self, execution: Ref, text: str, *, id: str | None = None) -> dict:
        return await self.call(
            "intervention.submit",
            target=execution.wire(),
            mode="steer",
            text=text,
            id=id if id is not None else str(uuid4()),
        )

    async def interrupt(self, execution: Ref, *, id: str | None = None) -> dict:
        return await self.call(
            "intervention.submit",
            target=execution.wire(),
            mode="interrupt",
            id=id if id is not None else str(uuid4()),
        )

    async def receipt(self, execution: Ref, id: str, *, after=0, wait_ms=0) -> dict:
        return await self.call(
            "intervention.get", target=execution.wire(), id=id, after=after, wait_ms=wait_ms
        )

    async def wait_receipt(self, execution: Ref, id: str) -> dict:
        """Wait for closure, which need not imply successful delivery."""
        after = 0
        while True:
            receipt = await self.receipt(execution, id, after=after, wait_ms=15000)
            if receipt["closed"]:
                return receipt
            after = len(receipt["evidence"])

    async def send_message(
        self, agent: Ref, text: str, *, id: str, context: Ref | None = None
    ) -> dict:
        """Deposit mail without choosing a turn. Save the ID before calling to retry safely."""
        scope = {"context": context.wire()} if context is not None else {}
        return await self.call("messages.send", target=agent.wire(), id=id, text=text, **scope)

    async def requests(
        self, execution: Ref, *, after: str | None = None, wait_ms: int = 0
    ) -> list[dict]:
        page = {"after": after} if after is not None else {}
        result = await self.call("requests.list", target=execution.wire(), wait_ms=wait_ms, **page)
        return result["items"]

    async def respond(self, execution: Ref, id: str, answer: str | bool) -> dict:
        return await self.call("requests.respond", target=execution.wire(), id=id, answer=answer)

    async def response_receipt(self, execution: Ref, id: str, *, after=0, wait_ms=0) -> dict:
        """Read evidence for a nonblocking reply using its original request ID."""
        return await self.call(
            "requests.receipt", target=execution.wire(), id=id, after=after, wait_ms=wait_ms
        )

    async def artifacts(self, execution: Ref) -> list[str]:
        names = []
        while True:
            page = await self.call("artifacts.list", target=execution.wire(), after=len(names))
            names.extend(page["items"])
            if len(page["items"]) < 64:
                return names

    async def artifact(self, execution: Ref, id: str) -> str:
        return (await self.call("artifacts.read", target=execution.wire(), id=id))["text"]
