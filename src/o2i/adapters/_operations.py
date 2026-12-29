"""Correlate native operations within one execution without publishing native IDs."""

from uuid import uuid4

from ..runtime import Execution


class Operations:
    def __init__(self, execution: Execution):
        self._execution = execution
        self._calls: dict[str, tuple[str, str] | None] = {}

    def request(self, native_id: str, kind: str) -> None:
        if not isinstance(native_id, str) or not native_id or native_id in self._calls:
            return
        key = uuid4().hex
        self._execution.operation(key, kind, "requested")
        self._calls[native_id] = key, kind

    def end(self, native_id: str, outcome: str, kind: str = "other", *, artifact=None) -> None:
        if not isinstance(native_id, str) or not native_id:
            return
        if native_id in self._calls:
            entry = self._calls[native_id]
            if entry is None:
                return
            key, kind = entry
        else:
            key = uuid4().hex  # Attached after the request. Report only the result.
        self._execution.operation(key, kind, "ended", outcome=outcome, artifact=artifact)
        self._calls[native_id] = None  # Ignore replays, including a late request.

    def clear(self) -> None:
        self._calls.clear()
