"""Bind a host-owned response stream from the Claude Agent SDK for Python."""

from typing import Protocol

from ..model import Ref
from ..runtime import Authority, Execution
from ._operations import Operations

_KINDS = {
    "Read": "read",
    "Glob": "search",
    "Grep": "search",
    "WebSearch": "search",
    "WebFetch": "read",
    "Bash": "execute",
    "Edit": "write",
    "Write": "write",
    "Agent": "delegate",
}


class _StreamingClient(Protocol):
    async def interrupt(self) -> None: ...


class _Result(Protocol):
    subtype: str
    is_error: bool


class ClaudeResponse:
    """Observe one response. An interruptible client must be exclusive to it."""

    def __init__(
        self,
        authority: Authority,
        *,
        agent: Ref | None = None,
        context: Ref | None = None,
        exclusive_client: _StreamingClient | None = None,
    ):
        self._client = exclusive_client
        self.execution = authority.start(
            agent,
            context,
            handler=self._interrupt if exclusive_client is not None else None,
            modes=("interrupt",) if exclusive_client is not None else (),
            observations=("operations",),
        )
        self._operations = Operations(self.execution)

    def block(self, block, *, artifact: str | None = None) -> None:
        """Forward top-level ToolUseBlock and ToolResultBlock from this response only."""
        if self.execution.state != "active":
            return
        # Recognize the SDK's block types without making the SDK a dependency.
        if type(block).__name__ == "ToolUseBlock":
            self._operations.request(block.id, _KINDS.get(block.name, "other"))
        elif type(block).__name__ == "ToolResultBlock":
            flag = getattr(block, "is_error", None)
            outcome = "failed" if flag is True else "succeeded" if flag is False else "unknown"
            self._operations.end(block.tool_use_id, outcome, artifact=artifact)

    async def _interrupt(
        self, execution: Execution, intervention_id: str, mode: str, text: str | None
    ) -> None:
        if execution is not self.execution or execution.state != "active":
            execution.report(intervention_id, "stale")
            return
        if mode != "interrupt" or self._client is None:
            execution.report(intervention_id, "rejected")
            return
        await self._client.interrupt()
        if execution.state == "active":
            execution.report(intervention_id, "acknowledged")

    def result(self, message: _Result) -> None:
        """Forward exactly this response's ResultMessage from receive_response()."""
        if self.execution.state != "active":
            return
        if getattr(message, "terminal_reason", None) in ("aborted_streaming", "aborted_tools"):
            state = "interrupted"
        elif message.subtype == "success" and message.is_error is False:
            state = "completed"
        else:
            state = "failed"
        self.execution.finish(state)
        self._operations.clear()
        self._client = None
