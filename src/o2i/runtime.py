"""A single-loop reference authority. Hosting an execution never starts a model."""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from itertools import islice
from typing import TYPE_CHECKING
from uuid import uuid4

from .model import MODES, Ref, identifier, string, timestamp
from .wire import RpcError, validate_structure

if TYPE_CHECKING:
    from .inbox import Inbox

Handler = Callable[["Execution", str, str, str | None], Awaitable[None]]

DENIED = -32001
STALE = -32002
UNSUPPORTED = -32003
CONFLICT = -32004
GAP = -32005
LIMIT = -32006


class Signal:
    """Single-threaded, edge-triggered wakeup shared by all current readers."""

    def __init__(self):
        self.changed = asyncio.Event()

    def wake(self):
        self.changed.set()
        self.changed = asyncio.Event()


@dataclass
class Pending:
    kind: str
    prompt: str
    future: asyncio.Future | None = None
    recipient: str | None = None
    handler: Handler | None = None

    def visible(self, subject: str) -> bool:
        if self.future is not None:
            return not self.future.done()
        return self.recipient == subject


class Receipt(Signal):
    def __init__(self, subject: str, key: str, mode: str, text: str | None):
        super().__init__()
        self.subject = subject
        self.id = key
        self.mode = mode
        self.text = text
        self.started = time.monotonic()
        self.evidence: list[dict] = []
        self.dispatched = False
        self.closed = False
        self.add("accepted")

    def add(self, stage: str):
        if self.closed:
            return
        self.evidence.append(
            {
                "stage": stage,
                "at": timestamp(),
                "elapsed_ms": int((time.monotonic() - self.started) * 1000),
            }
        )
        if stage in {"model_visible", "interrupted", "unknown", "rejected", "stale"}:
            self.closed = True
        self.wake()

    def snapshot(self, ref: Ref) -> dict:
        return {
            "execution": ref.wire(),
            "id": self.id,
            "mode": self.mode,
            "evidence": [dict(e) for e in self.evidence],
            "closed": self.closed,
        }


class Execution(Signal):
    """Only the owning harness may publish observations and terminal state."""

    def __init__(self, ref, agent, context, handler, modes, retention, observations=()):
        super().__init__()
        self.ref: Ref = ref
        self.agent: Ref | None = agent
        self.context: Ref | None = context
        self.handler: Handler | None = handler
        self.modes = frozenset(modes)
        if not self.modes <= set(MODES) or (self.modes and not callable(handler)):
            raise ValueError("Advertised modes need a handler")
        self.observations = frozenset(observations)
        if not self.observations <= {"operations", "progress"}:
            raise ValueError("Unknown observation family")
        self._open: dict[str, dict] = {}
        self._ended: set[str] = set()
        self._progress: str | None = None
        self.state = "active"
        self.cursor = 0
        self.events: deque[dict] = deque(maxlen=retention)
        self.receipts: dict[str, Receipt] = {}
        self.pending: dict[str, Pending] = {}
        self.artifacts: dict[str, str] = {}
        self._jobs: set[asyncio.Task] = set()
        self._steers = asyncio.Lock()
        self._record("execution.started", {})

    def _record(self, event: str, data: dict):
        self.cursor += 1
        self.events.append({"seq": self.cursor, "at": timestamp(), "type": event, "data": data})
        self.wake()

    def emit(self, event: str, data: dict):
        """Publish explicitly selected, non-secret data. Snapshot it before returning."""
        if self.state != "active":
            raise RuntimeError("Execution ended")
        if identifier(event).startswith(
            ("execution.", "operation.", "progress.")
        ) or not isinstance(data, dict):
            raise ValueError("Expected an adapter event and an object")
        self._record(event, self._checked_data(data))

    @staticmethod
    def _checked_data(data: dict) -> dict:
        # Reject unencodable data before appending it to every reader's stream.
        # A successful events.read frame nests data under result.items[i].data.
        validate_structure(data, depth=4)
        payload = json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > 8192:
            raise ValueError("Event data exceeds 8192 bytes")
        return json.loads(payload)

    def progress(self, text: str):
        """Publish a public claim without sending mail or granting reply rights."""
        if self.state != "active" or "progress" not in self.observations:
            raise ValueError("Progress requires an active execution with progress enabled")
        data = self._checked_data({"text": string(text, 2048)})
        self._progress = text
        self._record("progress.updated", data)

    def operation(self, operation_id: str, kind: str, phase: str, *, outcome=None, artifact=None):
        """Record one witnessed stage. An end can be the first event for an operation."""
        if self.state != "active" or "operations" not in self.observations:
            raise ValueError("Operations require an active execution with operations enabled")
        if kind not in ("read", "search", "write", "execute", "interact", "delegate", "other"):
            raise ValueError("Unknown operation kind")
        data = {"operation_id": identifier(operation_id), "kind": kind}
        current = self._open.get(operation_id)
        if operation_id in self._ended or (current and current["kind"] != kind):
            raise ValueError("Operation already ended or changed kind")
        if phase == "ended":
            if outcome not in ("succeeded", "failed", "denied", "cancelled", "unknown"):
                raise ValueError("Expected a terminal operation outcome")
            data["outcome"] = outcome
            if artifact is not None:
                if identifier(artifact) not in self.artifacts:
                    raise ValueError("Publish the artifact before referring to it")
                data["artifact"] = artifact
            self._open.pop(operation_id, None)
            self._ended.add(operation_id)
        else:
            if phase not in ("requested", "started") or outcome is not None or artifact is not None:
                raise ValueError("Invalid operation phase or result")
            if current and (phase != "started" or current["phase"] != "requested"):
                raise ValueError("Duplicate or out-of-order operation")
            self._open[operation_id] = {**data, "phase": phase}
        self._record("operation." + phase, data)

    def observation_snapshot(self) -> dict:
        """Only for readers granted event access. Open means no observed end."""
        result = {}
        if "operations" in self.observations:
            result["open_operations"] = [dict(op) for op in islice(self._open.values(), 64)]
            result["operations_truncated"] = len(self._open) > 64
        if self._progress is not None:
            result["progress"] = {"text": self._progress}
        return result

    def publish(self, name: str, text: str):
        """Opt in a small, immutable text artifact. Names are opaque, never paths."""
        if self.state != "active" or identifier(name) in self.artifacts:
            raise ValueError("Cannot publish this artifact")
        self.artifacts[name] = string(text, 65536)

    async def ask(self, kind: str, prompt: str, *, timeout: float = 60) -> bool | str:
        """Expose a pending input or approval. Only the host applies the answer."""
        if self.state != "active" or kind not in ("input", "approval"):
            raise ValueError("Expected a live request")
        rid = str(uuid4())
        future = asyncio.get_running_loop().create_future()
        self.pending[rid] = Pending(kind, string(prompt), future)
        self.wake()
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending.pop(rid, None)
            self.wake()

    def invite(self, prompt: str, *, recipient: str, handler: Handler) -> str:
        """Open a single, execution-bound input without suspending the caller."""
        if self.state != "active" or not callable(handler):
            raise ValueError("Expected live work and a response handler")
        key = str(uuid4())
        self.pending[key] = Pending(
            "input", string(prompt), recipient=string(recipient, 256), handler=handler
        )
        self.wake()
        return key

    def respond(self, key: str, subject: str, answer: str | bool) -> Receipt | None:
        """Resolve once. Nothing awaits between checking the target and consuming its ID."""
        req = self.pending.get(key)
        if self.state != "active" or req is None or not req.visible(subject):
            raise RpcError(STALE, "Request no longer pending")
        if req.kind == "approval":
            if type(answer) is not bool:
                raise ValueError("Approval requires a boolean")
        else:
            string(answer)
        if req.future is not None:
            req.future.set_result(answer)
            self.wake()
            return None
        if len(self.receipts) >= 1024:
            raise RpcError(LIMIT, "Receipt limit reached")
        del self.pending[key]
        self.wake()
        return self._schedule(Receipt(subject, key, "response", answer), req.handler)

    def finish(self, state: str = "completed"):
        if state not in ("completed", "failed", "interrupted"):
            raise ValueError("Invalid terminal state")
        if state == self.state:
            return
        if self.state != "active":
            raise RuntimeError("Terminal states cannot change")
        self.state = state
        self._record("execution.ended", {"state": state})
        self.release()

    def release(self):
        """Retire input and settle pending receipts without inventing a terminal event."""
        state = self.state
        self.handler = None
        if state == "active":
            self.modes = frozenset()
        for pending in self.pending.values():
            if pending.future is not None and not pending.future.done():
                reason = "Binding detached" if state == "active" else "Execution ended"
                pending.future.set_exception(RuntimeError(reason))
        self.pending.clear()
        for receipt in self.receipts.values():
            if receipt.closed:
                continue
            if not receipt.dispatched:
                receipt.add("stale")
            elif receipt.mode == "interrupt" and state == "interrupted":
                receipt.add("interrupted")
            elif receipt.mode == "interrupt" and state == "completed":
                receipt.add("stale")
            elif receipt.evidence[-1]["stage"] == "delivered":
                receipt.closed = True
                receipt.wake()
            else:
                receipt.add("unknown")

    def report(self, intervention_id: str, stage: str):
        """Record only facts actually witnessed by the adapter."""
        r = self.receipts[intervention_id]
        if r.closed:
            return
        progress = ["accepted", "acknowledged", "delivered", "model_visible"]
        last = r.evidence[-1]["stage"]
        if stage in ("rejected", "stale", "unknown"):
            if last == "delivered":
                raise ValueError("Already delivered")
        elif stage not in progress[1:] or (r.mode == "interrupt" and stage != "acknowledged"):
            raise ValueError("Invalid evidence")
        elif progress.index(stage) <= progress.index(last):
            return  # Late acknowledgements cannot regress stronger evidence.
        r.add(stage)

    def submit(self, subject: str, key: str, mode: str, text: str | None) -> Receipt:
        # No await between validation, reserving the ID, and queuing the job.
        if mode not in MODES or (mode == "steer") != (text is not None):
            raise ValueError("Only steer takes text")
        if text is not None:
            string(text)
        if key in self.pending:
            raise RpcError(CONFLICT, "ID reserved for a request")
        if key in self.receipts:
            existing = self.receipts[key]
            if (existing.subject, existing.mode, existing.text) != (subject, mode, text):
                raise RpcError(CONFLICT, "Intervention ID conflict")
            return existing
        if self.state != "active":
            raise RpcError(STALE, "Target execution ended")
        if mode not in self.modes:
            raise RpcError(UNSUPPORTED, "Unsupported intervention")
        if len(self.receipts) >= 1024:
            raise RpcError(LIMIT, "Receipt limit reached")
        if mode == "interrupt" and any(
            r.mode == mode and not r.closed for r in self.receipts.values()
        ):
            raise RpcError(CONFLICT, "Interrupt pending")
        return self._schedule(Receipt(subject, key, mode, text), self.handler)

    def _schedule(self, r: Receipt, handler: Handler) -> Receipt:
        self.receipts[r.id] = r
        task = asyncio.create_task(self._dispatch(r, handler))
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        return r

    async def _dispatch(self, r: Receipt, handler: Handler):
        # Serialize input in admission order. Interrupt has its own lane.
        async def invoke():
            if self.state == "active" and not r.closed:
                r.dispatched = True
                await handler(self, r.id, r.mode, r.text)

        try:
            if r.mode in ("steer", "response"):
                async with self._steers:
                    await invoke()
            else:
                await invoke()
        except (Exception, asyncio.CancelledError):  # noqa: BLE001
            # A lost native RPC response is not a negative acknowledgement.
            if not r.closed and r.evidence[-1]["stage"] != "delivered":
                r.add("unknown")


class Authority(Signal):
    """One namespace per instance. Resource references are never recycled."""

    def __init__(self, *, retention: int = 512):
        super().__init__()
        if type(retention) is not int or retention < 1:
            raise ValueError("Invalid event retention")
        self.retention = retention
        self.id = str(uuid4())
        self.labels: dict[Ref, str] = {}
        self.members: dict[Ref, list[Ref]] = {}
        self.executions: dict[Ref, Execution] = {}
        self.inboxes: dict[tuple[Ref, Ref | None], Inbox] = {}
        self._mail_ids: dict[tuple[Ref, str, str], Ref | None] = {}

    def inbox(self, agent: Ref, *, context: Ref | None = None) -> Inbox:
        """Opt one local recipient and exact partition into messaging."""
        from .inbox import Inbox

        if agent.kind != "agent" or agent not in self.labels:
            raise ValueError("Expected a local agent")
        if context is not None and context not in self.members:
            raise ValueError("Expected a local context")
        partition = agent, context
        if partition not in self.inboxes:
            self.inboxes[partition] = Inbox(agent, context, self._mail_ids)
        return self.inboxes[partition]

    def _allocate(self, kind: str, id: str | None):
        ref = Ref(self.id, kind, str(uuid4()) if id is None else id)
        if ref in self.labels or ref in self.executions:
            raise ValueError("Resource already exists")
        return ref

    def agent(self, label: str, *, id: str | None = None) -> Ref:
        ref = self._allocate("agent", id)
        self.labels[ref] = string(label, 256)
        return ref

    def context(self, label: str, *, id: str | None = None) -> Ref:
        ref = self._allocate("context", id)
        self.labels[ref] = string(label, 256)
        self.members[ref] = []
        return ref

    def start(
        self,
        agent: Ref | None = None,
        context: Ref | None = None,
        *,
        handler: Handler | None = None,
        modes: Iterable[str] = (),
        observations: Iterable[str] = (),
        id: str | None = None,
    ) -> Execution:
        """Register existing work. Neither a context nor a consumer is required."""
        for kind, link in (("agent", agent), ("context", context)):
            if link is not None and (link not in self.labels or link.kind != kind):
                raise ValueError(f"Expected local {kind}")
        ref = self._allocate("execution", id)
        work = Execution(ref, agent, context, handler, modes, self.retention, observations)
        self.executions[ref] = work
        if context is not None:
            self.members[context].append(ref)
            self.wake()
        return work
