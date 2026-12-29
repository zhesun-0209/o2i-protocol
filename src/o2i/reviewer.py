"""A small example policy for an independent reviewer. No native runtime imports."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from uuid import uuid4

from .client import Remote
from .model import Ref, string
from .runtime import CONFLICT, DENIED, LIMIT, STALE, UNSUPPORTED
from .wire import RpcError

Decide = Callable[[dict, str | None], Awaitable[str | None]]


async def _default(event: dict, evidence: str | None) -> str:
    return "An operation failed. Check the result and verify your next step before proceeding."


class Reviewer:
    """Watch one execution. At most one automatic action, independent of harness.

    A custom decision receives a failure event and optional authorized artifact.
    Return None to stay silent. No decision is made from a private question,
    a public progress claim, or a denial. Action IDs are fixed before I/O.
    """

    def __init__(
        self,
        remote: Remote,
        execution: Ref,
        *,
        notify: Ref | None = None,
        context: Ref | None = None,
        decide: Decide = _default,
        after: int = 0,
        steer: bool = True,
    ):
        if context is not None and notify is None:
            raise ValueError("A mail context needs a recipient")
        self.remote, self.execution = remote, execution
        self.notify, self.context, self.decide = notify, context, decide
        self.steer = steer
        self.closed = False
        self.cursor = after
        self._lock = asyncio.Lock()
        self.action_id: str | None = None

    async def review(self, *, wait_ms: int = 0) -> list[dict]:
        """Read through a fixed cursor. Never repeat an ambiguous automatic action."""
        async with self._lock:
            rows = []
            page = await self.remote.read(self.execution, after=self.cursor, wait_ms=wait_ms)
            if not page["items"]:
                self.closed = page["closed"]
                return rows
            state = await self.remote.status(self.execution)
            end = state["cursor"]
            if "operations" not in state["observations"]:
                self.cursor = end
                self.closed = state["state"] != "active"
                return rows
            while True:
                for event in page["items"]:
                    if event["seq"] > end:
                        return rows
                    data = event["data"]
                    if event["type"] == "operation.ended" and data["outcome"] in (
                        "failed",
                        "denied",
                    ):
                        rows.append(await self._consider(event, end))
                    self.cursor = event["seq"]
                if self.cursor >= end:
                    self.closed = state["state"] != "active"
                    return rows
                page = await self.remote.read(self.execution, after=self.cursor)
                if not page["items"]:
                    raise RuntimeError("Execution history stopped before its advertised cursor")

    async def _consider(self, event: dict, end: int) -> dict:
        data = event["data"]
        row = {
            "seq": event["seq"],
            "operation_id": data["operation_id"],
            "outcome": data["outcome"],
            "action": "observe",
        }
        # Do not react retrospectively to a superseded failure or bypass a denial.
        if self.action_id or data["outcome"] == "denied" or event["seq"] != end:
            return row
        evidence = None
        if "artifact" in data:
            try:
                evidence = await self.remote.artifact(self.execution, data["artifact"])
            except RpcError as error:
                if error.code != DENIED:
                    raise
                return row
        text = await self.decide(event, evidence)
        if text is None:
            return row
        status = await self.remote.status(self.execution)
        if status["state"] != "active" or status["cursor"] != end:
            return {**row, "action": "stale"}
        if self.steer and "steer" in status["allowed"]:
            action = "steer"
        elif self.notify is not None:
            action = "message"
        else:
            return row
        string(text)
        # Claim before I/O. A cancelled caller retains the ID for an explicit receipt check.
        self.action_id = str(uuid4())
        row.update(id=self.action_id, action=action)
        try:
            if action == "steer":
                result = await self.remote.steer(self.execution, text, id=row["id"])
            else:
                result = await self.remote.send_message(
                    self.notify, text, id=row["id"], context=self.context
                )
        except (ConnectionError, TimeoutError):
            return {**row, "action": "unknown", "attempted": action}
        except RpcError as error:
            if error.code not in (STALE, DENIED, LIMIT, CONFLICT, UNSUPPORTED):
                raise
            return {
                **row,
                "action": "stale" if error.code == STALE else "rejected",
                "code": error.code,
            }
        return {**row, "receipt": result}
