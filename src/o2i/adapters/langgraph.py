"""Observe one LangGraph invocation or one exact Agent Server run."""

import json
from collections.abc import Awaitable, Callable

from ..model import Ref
from ..runtime import Authority, Execution
from ._operations import Operations

_TERMINAL = {
    "success": "completed",
    "interrupted": "interrupted",
    "error": "failed",
    "timeout": "failed",
}


class LangGraphRun:
    """Feed one run's v2 parts or SDK StreamParts. Only Agent Server can cancel by ID."""

    def __init__(
        self,
        authority: Authority,
        *,
        run_id: str,
        thread_id: str | None = None,
        agent: Ref | None = None,
        context: Ref | None = None,
        cancel: Callable[..., Awaitable[None]] | None = None,
    ):
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("A native run ID is required")
        if thread_id is not None and (not isinstance(thread_id, str) or not thread_id):
            raise ValueError("Invalid thread ID")
        if cancel is not None and (not thread_id or not callable(cancel)):
            raise ValueError("Cancellation requires a thread ID and runs.cancel")
        self._run, self._thread, self._cancel = run_id, thread_id, cancel
        self.execution = authority.start(
            agent,
            context,
            observations=("operations",),
            modes=("interrupt",) if cancel is not None else (),
            handler=self._interrupt if cancel is not None else None,
        )
        self._operations = Operations(self.execution)

    async def _interrupt(self, work: Execution, key: str, mode: str, text: str | None):
        if work is not self.execution or work.state != "active":
            work.report(key, "stale")
            return
        if mode != "interrupt" or self._cancel is None:
            work.report(key, "rejected")
            return
        await self._cancel(self._thread, self._run, wait=False, action="interrupt")
        if work.state == "active":
            work.report(key, "acknowledged")

    def status(self, record: dict):
        """Pass the run record returned by runs.get, never a thread-level summary."""
        if self.execution.state != "active" or not isinstance(record, dict):
            return
        if record.get("run_id") != self._run or record.get("thread_id") != self._thread:
            return
        status = record.get("status")
        terminal = _TERMINAL.get(status) if isinstance(status, str) else None
        if terminal:
            self.execution.finish(terminal)
            self._operations.clear()

    def observe(self, part):
        """The host must supply a dedicated stream. Task frames usually omit the run ID."""
        if self.execution.state != "active":
            return
        if isinstance(part, dict):
            event, ns, data = part.get("type"), part.get("ns", ()), part.get("data")
        elif isinstance(getattr(part, "event", None), str):
            event, *ns = part.event.split("|")
            data = getattr(part, "data", None)
        else:
            return
        if not isinstance(ns, (list, tuple)) or not all(isinstance(x, str) for x in ns):
            return
        if not isinstance(data, dict) or data.get("run_id", self._run) != self._run:
            return
        if data.get("thread_id", self._thread) != self._thread:
            return
        if event == "gap":
            self.execution.emit("langgraph.gap", {})
            return
        if event == "end" and not ns:
            self.status({"thread_id": self._thread, **data})
            return
        task_id = data.get("id")
        if event != "tasks" or not isinstance(task_id, str) or not task_id:
            return
        key = json.dumps([ns, task_id])
        if "input" in data and "triggers" in data:
            # A scheduled task may instead be satisfied from a checkpoint.
            self._operations.request(key, "other")
        elif {"error", "interrupts", "result"} <= data.keys() and data["interrupts"] in ([], ()):
            outcome = "failed" if data["error"] is not None else "succeeded"
            self._operations.end(key, outcome)
