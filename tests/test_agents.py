"""Optional real OpenAI Agents SDK tests. Only an in-process ScriptedModel is used."""

import asyncio
from uuid import uuid4

import pytest

from o2i import Authority, Grant, Remote, RpcError
from o2i.adapters.agents import AgentsRun
from o2i.protocol import dispatch
from o2i.reviewer import Reviewer
from o2i.runtime import STALE

sdk = pytest.importorskip("agents")
testing = pytest.importorskip("agents.testing")
config = sdk.RunConfig(tracing_disabled=True)


@pytest.fixture(autouse=True)
def offline_environment(monkeypatch):
    # The SDK initializes its trace exporter even when tracing is disabled.
    # These local fixtures require neither an API key nor an HTTP/SOCKS proxy.
    for name in ("OPENAI_API_KEY", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


class Peer:
    def __init__(self, owner, ref):
        self.owner = owner
        self.grant = Grant({"observe.events", "observe.status", "intervene.steer"}, {ref})

    async def call(self, method, params):
        return await dispatch(self.owner, self.grant, method, params)


def answer(text):
    return [testing.assistant_message(text)]


async def drain(binding):
    async for _ in binding.stream_events():
        pass


def held(entered, release):
    async def wait(call):
        entered.set()
        await release.wait()
        return answer("unmodified")

    return testing.ModelStep.respond(wait)


def inputs(model):
    return [[i["content"] for i in call.input if i.get("role") == "user"] for call in model.calls]


async def test_agents_reviewer_targets_one_run_and_only_declares_witnessed_evidence():
    owner = Authority()
    entered, release = asyncio.Event(), asyncio.Event()
    marker = str(uuid4())

    @sdk.function_tool(
        custom_data_extractor=lambda ctx: {
            "o2i_outcome": "failed" if ctx.output == 9 else "succeeded"
        }
    )
    def check() -> int:
        return 9

    model = testing.ScriptedModel(
        [
            [testing.function_call("check", {}, call_id="private-id")],
            held(entered, release),
            answer("corrected"),
        ]
    )
    binding = AgentsRun(
        owner, sdk.Agent(name="Worker", model=model, tools=[check]), "original", run_config=config
    )
    work = binding.execution
    remote = Remote(Peer(owner, work.ref), owner.id)

    async def decide(event, artifact):
        assert event["data"]["outcome"] == "failed"
        return marker

    review = Reviewer(remote, work.ref, decide=decide)
    async with asyncio.timeout(5):
        reader = asyncio.create_task(drain(binding))
        try:
            await entered.wait()
            (row,) = await review.review()
            assert row["action"] == "steer"
            await reader
        finally:
            release.set()
            await reader
    model.assert_complete()
    assert inputs(model) == [["original"], ["original"], ["original", marker]]
    assert binding.result.final_output == "corrected"
    receipt = await remote.receipt(work.ref, row["id"])
    assert [v["stage"] for v in receipt["evidence"]] == ["accepted", "acknowledged", "unknown"]
    assert receipt["closed"] and work.state == "completed"
    ops = [e["data"] for e in work.events if e["type"].startswith("operation.")]
    assert len(ops) == 2 and ops[0]["operation_id"] == ops[1]["operation_id"]
    assert all(v not in str(work.events) for v in ("private-id", marker, "original", "check"))
    assert config.input_queue is None
    with pytest.raises(RpcError) as stale:
        await remote.steer(work.ref, "too late")
    assert stale.value.code == STALE
    with pytest.raises(RuntimeError):
        await drain(binding)


async def test_agents_parallel_runs_are_exclusive_and_interrupt_needs_terminal_evidence():
    owner = Authority()
    agent, ctx = owner.agent("worker"), owner.context("review")
    entered, release = asyncio.Event(), asyncio.Event()
    entered2, release2 = asyncio.Event(), asyncio.Event()
    left = testing.ScriptedModel([held(entered, release)])
    right = testing.ScriptedModel([held(entered2, release2), answer("right done")])

    def bind(m):
        return AgentsRun(
            owner,
            sdk.Agent(name="Worker", model=m),
            "original",
            agent_ref=agent,
            context_ref=ctx,
            run_config=config,
        )

    one, two = bind(left), bind(right)
    async with asyncio.timeout(5):
        readers = [asyncio.create_task(drain(e)) for e in (one, two)]
        try:
            await asyncio.gather(entered.wait(), entered2.wait())
            stop = one.execution.submit("peer", str(uuid4()), "interrupt", None)
            key = str(uuid4())
            receipt = two.execution.submit("peer", key, "steer", "right only")
            assert two.execution.submit("peer", key, "steer", "right only") is receipt
            await asyncio.gather(*readers)
        finally:
            release.set()
            release2.set()
            await asyncio.gather(*readers, return_exceptions=True)
    assert one.result.run_loop_task.cancelled()
    assert one.execution.state == "interrupted" and two.execution.state == "completed"
    assert [v["stage"] for v in stop.evidence] == ["accepted", "acknowledged", "interrupted"]
    assert inputs(left) == [["original"]]
    assert inputs(right) == [["original"], ["original", "right only"]]


async def test_agents_unread_correction_expires_on_limit_and_unclassified_output_stays_unknown():
    entered, release = asyncio.Event(), asyncio.Event()

    @sdk.function_tool
    async def hold() -> str:
        entered.set()
        await release.wait()
        return "succeeded"

    host = Authority()
    worker = sdk.Agent(
        name="Worker",
        tools=[hold],
        model=testing.ScriptedModel(
            [[testing.function_call("hold", {}, call_id="c1")], answer("next")]
        ),
    )
    first = AgentsRun(host, worker, "old", run_config=config, max_turns=1)
    async with asyncio.timeout(5):
        reader = asyncio.create_task(drain(first))
        try:
            await entered.wait()
            old = first.execution.submit("peer", str(uuid4()), "steer", "must not survive")
            await asyncio.sleep(0)
            assert old.evidence[-1]["stage"] == "acknowledged"
        finally:
            release.set()
        with pytest.raises(sdk.MaxTurnsExceeded):
            await reader
    assert first.execution.state == "failed"
    assert old.evidence[-1]["stage"] == "unknown"
    assert any(e["data"].get("outcome") == "unknown" for e in first.execution.events)
    second = AgentsRun(host, worker, "fresh", run_config=config)
    await drain(second)
    assert inputs(worker.model) == [["old"], ["fresh"]]


async def test_agents_rejects_inherited_queues_and_preserves_native_approval():
    @sdk.function_tool(needs_approval=True)
    def protected() -> str:
        raise AssertionError("must never execute")

    host = Authority()
    model = testing.ScriptedModel([[testing.function_call("protected", {}, call_id="c1")]])
    agent = sdk.Agent(name="Worker", model=model, tools=[protected])
    queue = sdk.RunInputQueue()
    queue.add_input("earlier")
    with pytest.raises(ValueError):
        AgentsRun(host, agent, "new", run_config=sdk.RunConfig(input_queue=queue))
    assert queue.pending_input == ["earlier"] and not host.executions
    run = AgentsRun(host, agent, "fresh", run_config=config)
    # The native runner may stop before the host drains its last event.
    async with asyncio.timeout(5):
        await run.result.run_loop_task
        late = run.execution.submit("peer", str(uuid4()), "steer", "late")
        await asyncio.sleep(0)
        assert [step["stage"] for step in late.evidence] == ["accepted", "stale"]
    await drain(run)
    assert run.result.interruptions and run.result.final_output is None
    assert run.execution.state == "completed"  # stream returned to its host for approval
    assert not any(e["type"] == "operation.ended" for e in run.execution.events)
    assert inputs(model) == [["fresh"]]


async def test_agents_closing_the_reader_cancels_unfinished_work():
    entered, release = asyncio.Event(), asyncio.Event()
    model = testing.ScriptedModel([held(entered, release)])
    run = AgentsRun(Authority(), sdk.Agent(name="Worker", model=model), "work", run_config=config)
    stream = run.stream_events()
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            await anext(stream)
            await stream.aclose()
        assert run.result.run_loop_task.cancelled() and run.execution.state == "interrupted"
    finally:
        release.set()
