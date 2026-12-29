"""Host-owned agent mail, partitioned by exact recipient and context."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from uuid import uuid4

from .model import Grant, Ref, authority_id, string
from .runtime import CONFLICT, DENIED, LIMIT, Execution, Receipt
from .wire import RpcError


@dataclass(frozen=True, slots=True)
class Message:
    subject: str
    id: str
    text: str = field(repr=False)


@dataclass
class _Entry:
    message: Message
    original: Grant
    binding: tuple[Execution, str] | None = None


class Inbox:
    """A local partition. Only the receiving host can read or forward its messages."""

    def __init__(
        self, agent: Ref, context: Ref | None, seen: dict[tuple[Ref, str, str], Ref | None]
    ):
        self.agent, self.context = agent, context
        self._seen = seen
        self._entries: dict[tuple[str, str], _Entry] = {}
        self._unread: asyncio.Queue[Message] = asyncio.Queue()

    @property
    def items(self) -> tuple[Message, ...]:
        """Immutable history in admission order, including messages already received."""
        return tuple(entry.message for entry in self._entries.values())

    async def receive(self) -> Message:
        """Wait for and consume one unread message. Receiving never steers an execution."""
        return await self._unread.get()

    def _can_send(self, grant: Grant) -> bool:
        return (
            "message.send" in grant.scopes
            and grant.allows(self.agent)
            and (
                grant.allows(self.context)
                if self.context is not None
                else "message.send_unscoped" in grant.scopes
            )
        )

    def accept(self, grant: Grant, key: str, text: str) -> dict:
        """Admit once across this agent's partitions. Never disclose a local binding."""
        if not self._can_send(grant):
            raise RpcError(DENIED, "Access denied or resource unavailable")
        message = Message(grant.subject, authority_id(key), string(text))
        identity = (self.agent, grant.subject, key)
        if identity in self._seen:
            entry = self._entries.get((grant.subject, key))
            if entry is None or entry.message != message:
                raise RpcError(CONFLICT, "Message ID conflict")
        else:
            if len(self._entries) >= 1024:
                raise RpcError(LIMIT, "Inbox limit reached")
            self._seen[identity] = self.context
            self._entries[grant.subject, key] = _Entry(message, grant)
            self._unread.put_nowait(message)
        return {"id": key, "target": self.agent.wire(), "accepted": True}

    def forward(self, message: Message, work: Execution, grant: Grant) -> Receipt:
        """Use the sender's current grant. Bind once, even if the first target has ended."""
        entry = self._entries.get((message.subject, message.id))
        if (
            entry is None
            or entry.message is not message
            or grant.subject != message.subject
            or work.ref.authority != self.agent.authority
            or work.agent != self.agent
            or work.context != self.context
            or not self._can_send(grant)
            or any(
                "intervene.steer" not in g.scopes or not g.allows(work.ref)
                for g in (entry.original, grant)
            )
        ):
            raise RpcError(DENIED, "Access denied or resource unavailable")

        # Execution.submit deduplicates within one execution. Pin the target first
        # so parallel consumers cannot each dispatch a copy to different work.
        if entry.binding is None:
            entry.binding = work, str(uuid4())
        target, intervention_id = entry.binding
        if target is not work:
            raise RpcError(CONFLICT, "Message already bound to another execution")
        return work.submit(message.subject, intervention_id, "steer", message.text)
