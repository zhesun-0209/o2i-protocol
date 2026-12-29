"""Optional integration. Real local graph and SDK, simulated Agent Server transport."""

import asyncio
from types import SimpleNamespace
from typing import TypedDict
from uuid import uuid4

import pytest

from o2i import Authority, Grant, Remote
from o2i.adapters.langgraph import LangGraphRun
from o2i.protocol import dispatch
from o2i.reviewer import Reviewer

pytest.importorskip("langgraph.graph")


class State(TypedDict):
    value: str


async def test_parallel_failure_reaches_the_same_reviewer_without_exposing_state():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, StateGraph

    started, observed = asyncio.Event(), asyncio.Event()

    async def private_ok(state):
        await started.wait()
        return {"value": "private-output"}

    async def private_error(state):
        started.set()
        await observed.wait()
        raise ValueError("private-error")

    builder = StateGraph(State)
    for node in (private_ok, private_error):
        builder.add_node(node).add_edge(START, node.__name__)
    graph = builder.compile(checkpointer=InMemorySaver())
    host = Authority()
    actor, ctx = host.agent("Agent"), host.context("Thread")
    box = host.inbox(actor, context=ctx)
    native_id = uuid4()
    run = LangGraphRun(
        host, run_id=str(native_id), thread_id="private-thread", agent=actor, context=ctx
    )
    work = run.execution
    grant = Grant(
        {"observe.status", "observe.events", "message.send"}, resources={actor, ctx, work.ref}
    )

    async def call(method, params):
        return await dispatch(host, grant, method, params)

    remote = Remote(SimpleNamespace(call=call), host.id)
    reviewer = Reviewer(remote, work.ref, notify=actor, context=ctx)
    config = {"run_id": native_id, "configurable": {"thread_id": "private-thread"}}
    rows = []
    async with asyncio.timeout(10):
        with pytest.raises(ValueError, match="private-error"):
            async for part in graph.astream(
                {"value": "private-input"}, config, stream_mode="tasks", version="v2"
            ):
                run.observe(part)
                if work.events[-1]["data"].get("outcome") == "succeeded":
                    observed.set()
                rows.extend(await reviewer.review())
    work.finish("failed")
    assert await reviewer.review() == [] and reviewer.closed
    first, second, ok, failed = list(work.events)[1:-1]
    assert first["type"] == second["type"] == "operation.requested"
    assert {x["data"]["operation_id"] for x in (first, second)} == {
        x["data"]["operation_id"] for x in (ok, failed)
    }
    assert [x["data"]["outcome"] for x in (ok, failed)] == ["succeeded", "failed"]
    assert "private" not in str(work.events) and str(native_id) not in str(work.events)
    (row,) = rows
    assert row["action"] == "message" and box.items[0].id == row["id"] and not work.receipts


async def test_checkpoint_pause_and_resume_are_separate_invocations():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import START, StateGraph
    from langgraph.types import Command, interrupt

    def ask(state):
        return {"value": interrupt("private-question")}

    graph = (
        StateGraph(State).add_node(ask).add_edge(START, "ask").compile(checkpointer=InMemorySaver())
    )
    host = Authority()
    config = {"configurable": {"thread_id": "t"}}
    runs = []
    for entry in ({"value": "input"}, Command(resume="private-answer")):
        native_id = uuid4()
        run = LangGraphRun(host, run_id=str(native_id), thread_id="t")
        async for part in graph.astream(
            entry, {**config, "run_id": native_id}, stream_mode="tasks", version="v2"
        ):
            run.observe(part)
        run.execution.finish()
        runs.append(run.execution)
    paused, resumed = runs
    assert [e["type"] for e in paused.events] == [
        "execution.started",
        "operation.requested",
        "execution.ended",
    ]
    assert paused.ref != resumed.ref and resumed.events[-2]["data"]["outcome"] == "succeeded"
    assert "private" not in str([e.events for e in runs])


async def test_real_sdk_targets_one_run_with_mock_http():
    import httpx
    from langgraph_sdk.client import HttpClient, RunsClient

    calls = []

    class Frames(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'event: tasks|child\ndata: {"id":"foo","input":{},"triggers":[]}\n\n'
            yield b'event: end\ndata: {"run_id":"r","status":"interrupted"}\n\n'

    def accept(request):
        if request.method == "GET":
            assert request.url.path == "/threads/t/runs/r/stream"
            return httpx.Response(
                200, headers={"Content-Type": "text/event-stream"}, stream=Frames()
            )
        calls.append(request)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(
        base_url="https://fixture.invalid", transport=httpx.MockTransport(accept)
    ) as http:
        runs = RunsClient(HttpClient(http))
        run = LangGraphRun(Authority(), run_id="r", thread_id="t", cancel=runs.cancel)
        receipt = run.execution.submit("reviewer", str(uuid4()), "interrupt", None)
        # Dispatch and the HTTP client's response processing can span multiple ticks.
        async with asyncio.timeout(2):
            while receipt.evidence[-1]["stage"] == "accepted":
                await receipt.changed.wait()
        (request,) = calls
        assert request.method == "POST" and request.url.path == "/threads/t/runs/r/cancel"
        assert dict(request.url.params) == {"wait": "0", "action": "interrupt"}
        assert not receipt.closed and receipt.evidence[-1]["stage"] == "acknowledged"
        async for part in runs.join_stream("t", "r", stream_mode="tasks"):
            run.observe(part)
        assert run.execution.events[-2]["type"] == "operation.requested"
        assert receipt.closed and receipt.evidence[-1]["stage"] == "interrupted"
