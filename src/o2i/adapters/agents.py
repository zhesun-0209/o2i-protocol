"""Expose a single OpenAI Agents SDK streamed run with an exclusive input queue."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from ..model import Ref
from ..runtime import Authority, Execution
from ._operations import Operations

if TYPE_CHECKING:
    from agents import Agent, RunConfig


class AgentsRun:
    """Start one SDK run. Drain stream_events() once, including after cancellation."""

    def __init__(
        self,
        authority: Authority,
        starting_agent: Agent,
        prompt,
        *,
        agent_ref: Ref | None = None,
        context_ref: Ref | None = None,
        run_config: RunConfig | None = None,
        **options,
    ):
        from agents import RunConfig, RunInputQueue, Runner

        if run_config is not None and (
            not isinstance(run_config, RunConfig) or run_config.input_queue is not None
        ):
            raise ValueError("Use a RunConfig without a shared input queue")
        self._queue = RunInputQueue()
        config = replace(run_config or RunConfig(), input_queue=self._queue)
        self._consumed = False
        self.execution = authority.start(
            agent_ref,
            context_ref,
            handler=self._intervene,
            modes=("steer", "interrupt"),
            observations=("operations",),
        )
        self._operations = Operations(self.execution)
        try:
            self.result = Runner.run_streamed(starting_agent, prompt, run_config=config, **options)
        except BaseException:
            self.execution.finish("failed")
            raise

    async def _intervene(self, execution: Execution, key: str, mode: str, text: str | None) -> None:
        from agents import UserError

        task = self.result.run_loop_task
        if (
            execution is not self.execution
            or execution.state != "active"
            or self.result.is_complete
            or task is None
            or task.done()
            or task.cancelling()
        ):
            execution.report(key, "stale")
            return
        # No suspension between this guard and the effect on the bound run.
        if mode == "interrupt":
            self.result.cancel()
        elif mode == "steer" and text:
            try:
                self._queue.steer(text)
            except UserError:  # The SDK rejects over-capacity input before enqueueing.
                execution.report(key, "rejected")
                return
        else:
            execution.report(key, "rejected")
            return
        # The native queue returns no message ID or consumption receipt.
        execution.report(key, "acknowledged")

    def _observe(self, event):
        if event.type != "run_item_stream_event":
            return
        item = event.item
        if event.name == "tool_called":
            self._operations.request(item.call_id, "other")
        elif event.name == "tool_output":
            # Applications can attach a trusted outcome via a custom_data_extractor.
            # Free-form tool output may contain a formatted error or user content.
            outcome = (item.custom_data or {}).get("o2i_outcome")
            if outcome not in ("succeeded", "failed", "denied", "cancelled"):
                outcome = "unknown"
            self._operations.end(item.call_id, outcome)

    async def stream_events(self):
        """Pass original events to the host. Publish only correlated tool stages to peers."""
        if self._consumed:
            raise RuntimeError("This run already has a stream consumer")
        self._consumed = True
        result = self.result
        task = result.run_loop_task
        stream = result.stream_events()
        # An exception from the stream (for example a turn limit) can coexist
        # with is_complete=True and a successfully settled background task.
        status = "failed"
        try:
            async for event in stream:
                self._observe(event)
                yield event
            if result.run_loop_exception is not None:
                raise result.run_loop_exception
            if result.is_complete:
                status = "completed"
        except BaseException:
            # The native task can outlive its event reader. Stop before closing
            # the generator so its cleanup cannot wait on an abandoned request.
            if task is not None and not task.done():
                result.cancel()
            raise
        finally:
            try:
                await stream.aclose()
                if task is not None and not task.done():
                    await asyncio.gather(task, return_exceptions=True)
            finally:
                self._operations.clear()
                self._queue = None  # Never replay unused input into another invocation.
                self.execution.finish("interrupted" if task and task.cancelled() else status)
