"""Bind one existing Codex app-server turn without taking over its transport."""

from collections.abc import Awaitable, Callable
from uuid import uuid4

from ..model import Ref
from ..runtime import Authority, Execution
from ._operations import Operations

RPC = Callable[[str, dict], Awaitable[dict]]

_KINDS = {
    "commandExecution": "execute",
    "fileChange": "write",
    "webSearch": "search",
    "mcpToolCall": "other",
    "dynamicToolCall": "other",
}
_OUTCOMES = {
    "completed": "succeeded",
    "failed": "failed",
    "declined": "denied",
    "cancelled": "cancelled",
}


class CodexTurn:
    """Forward native notifications to notify(). Omit rpc for observation only."""

    def __init__(
        self,
        authority: Authority,
        *,
        thread_id: str,
        turn_id: str,
        rpc: RPC | None = None,
        agent: Ref | None = None,
        context: Ref | None = None,
    ):
        if not all(isinstance(value, str) and value for value in (thread_id, turn_id)):
            raise ValueError("Both native IDs are required")
        self._thread_id = thread_id
        self._turn_id = turn_id
        self._rpc = rpc
        self._pending: dict[str, str] = {}
        self.execution = authority.start(
            agent,
            context,
            handler=self._intervene if rpc is not None else None,
            modes=("steer", "interrupt") if rpc is not None else (),
            observations=("operations",),
        )
        self._operations = Operations(self.execution)

    def detach(self):
        """Release capabilities without claiming that the underlying turn ended."""
        self._rpc = None
        self._pending.clear()
        work = self.execution
        work.modes = frozenset()
        work.handler = None
        work.pending.clear()
        for receipt in work.receipts.values():
            if not receipt.closed:
                if receipt.evidence[-1]["stage"] == "delivered":
                    receipt.closed = True
                    receipt.wake()
                else:
                    receipt.add("unknown" if receipt.dispatched else "stale")

    def invite(self, prompt: str, *, recipient: str) -> str:
        """Offer one reply to an explicit message from this turn."""
        if self._rpc is None:
            raise ValueError("A read-only binding cannot apply replies")
        return self.execution.invite(prompt, recipient=recipient, handler=self._intervene)

    async def _intervene(
        self, execution: Execution, intervention_id: str, mode: str, text: str | None
    ) -> None:
        if execution is not self.execution or execution.state != "active":
            execution.report(intervention_id, "stale")
            return
        assert self._rpc is not None
        if mode == "interrupt":
            reply = await self._rpc(
                "turn/interrupt", {"threadId": self._thread_id, "turnId": self._turn_id}
            )
            if execution.state == "active":
                execution.report(intervention_id, "acknowledged" if reply == {} else "unknown")
            return
        if mode not in ("steer", "response") or not text:
            execution.report(intervention_id, "rejected")
            return

        # Use a fresh correlation ID even when different peers reuse a request ID.
        client_id = str(uuid4())
        self._pending[client_id] = intervention_id
        try:
            reply = await self._rpc(
                "turn/steer",
                {
                    "threadId": self._thread_id,
                    "expectedTurnId": self._turn_id,
                    "clientUserMessageId": client_id,
                    "input": [{"type": "text", "text": text}],
                },
            )
        except Exception:
            if self._pending.pop(client_id, None) is not None:
                raise
            return  # The echo or terminal notification won the race.

        if client_id not in self._pending or execution.state != "active":
            return
        if isinstance(reply, dict) and reply.get("turnId") == self._turn_id:
            execution.report(intervention_id, "acknowledged")
        else:
            del self._pending[client_id]
            execution.report(intervention_id, "unknown")

    def notify(self, method: str, params: dict, *, artifact: str | None = None) -> None:
        """Accept a trusted app-server notification. Export only redacted activity."""
        if self.execution.state != "active" or params.get("threadId") != self._thread_id:
            return
        if method == "turn/completed":
            turn = params.get("turn")
            if not isinstance(turn, dict) or turn.get("id") != self._turn_id:
                return
            status = turn.get("status")
            if status in ("completed", "interrupted", "failed"):
                self._pending.clear()
                self._operations.clear()
                self.execution.finish(status)
            return
        if (
            method not in ("item/started", "item/completed")
            or params.get("turnId") != self._turn_id
        ):
            return
        item = params.get("item")
        if not isinstance(item, dict):
            return
        item_type = item.get("type")
        # Private reasoning has no public state transition. Even an empty marker
        # would invalidate in-flight reviews and reveal reasoning boundaries.
        if not isinstance(item_type, str) or item_type == "reasoning":
            return
        kind = _KINDS.get(item_type)
        if kind:
            # An item can be announced before approval. Never infer execution
            # from item/started or success from item/completed alone.
            if method == "item/started":
                self._operations.request(item.get("id"), kind)
            else:
                status = item.get("status")
                outcome = _OUTCOMES.get(status, "unknown") if isinstance(status, str) else "unknown"
                if (
                    item_type == "dynamicToolCall"
                    and item.get("success") is False
                    and outcome not in ("denied", "cancelled")
                ):
                    outcome = "failed"
                self._operations.end(item.get("id"), outcome, kind, artifact=artifact)
            return
        # A provider may echo the input before the RPC response arrives.
        if item.get("type") == "userMessage" and isinstance(item.get("clientId"), str):
            intervention_id = self._pending.pop(item["clientId"], None)
            if intervention_id is not None:
                self.execution.report(intervention_id, "delivered")
        self.execution.emit("activity", {"kind": method.replace("/", "_")})
