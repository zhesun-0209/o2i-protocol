"""Session ownership, turn races, and lost native connections."""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from o2i import Grant, RpcError
from o2i.codex import Codex, NativeError, native
from o2i.protocol import dispatch


def notify(session, method, turn="one", thread="t", **extra):
    session.notify(method, {"threadId": thread, "turn": {"id": turn, **extra}})


def test_borrowed_stream_isolation_and_detach():
    a, b = Codex.bind("a"), Codex.bind("b")
    for client in (a, b):
        notify(client, "turn/started", thread="a")
        notify(client, "turn/started", thread="b")
        notify(client, "turn/started", thread="a")
        notify(client, "turn/completed", thread="a", status="completed")
    assert a.turn is None and b.turn.execution.state == "active"
    assert len(a.authority.executions) == len(b.authority.executions) == 1
    assert not b.turn.execution.modes
    a.detach()
    notify(a, "turn/started", "two", "a")
    assert a.turn is None
    notify(b, "turn/completed", thread="b", status="interrupted")
    notify(b, "turn/started", "two", "b")
    assert len(b.authority.members[b.context]) == 2


async def test_native_loss_during_dispatch_does_not_target_successor():
    called = []
    started, release = asyncio.Event(), asyncio.Event()

    async def rpc(method, params):
        called.append((method, params))
        started.set()
        await release.wait()
        return {"turnId": "one"}

    session = Codex.bind("t", turn_id="one", rpc=rpc)
    work = session.turn.execution
    first, queued = [work.submit("peer", str(uuid4()), "steer", text) for text in ("a", "b")]
    await asyncio.wait_for(started.wait(), 1)
    session.notify("thread/closed", {"threadId": "t"})
    release.set()
    await asyncio.gather(*work._jobs)
    with pytest.raises(NativeError, match="lost"):
        await session.wait_closed()
    assert work.state == "active" and not work.modes  # Never infer a terminal state.
    assert first.evidence[-1]["stage"] == "unknown"
    assert queued.evidence[-1]["stage"] == "stale" and len(called) == 1
    assert called[0][1]["expectedTurnId"] == "one"
    with pytest.raises(RpcError):
        work.submit("peer", str(uuid4()), "interrupt", None)
    with pytest.raises(NativeError):
        await session.start("must not launch")


class Fixture:
    def __init__(self):
        self.notify = self.on_loss = None
        self.current_id = "one"
        self.calls = []
        self.transition = False

    @asynccontextmanager
    async def connect(self, path):
        yield self

    async def loaded(self):
        for key in ["t", "ephemeral", "gone"]:
            yield key

    async def describe(self, thread):
        if thread == "gone":
            raise native.Refused("unloaded")
        return {"thread": thread, "status": "active"} if thread == "t" else None

    async def current(self, thread):
        return self.current_id

    async def rpc(self, method, params):
        self.calls.append(method)
        if method == "thread/resume":
            assert params == {"threadId": "t", "excludeTurns": True}
            if self.transition:
                notify(self, "turn/completed", status="completed")
                notify(self, "turn/started", "two")
                self.current_id = "two"
            self.notify(
                "item/completed",
                {
                    "threadId": "t",
                    "turnId": self.current_id,
                    "item": {"id": "private", "type": "commandExecution", "status": "failed"},
                },
            )
            return {"thread": {"id": "t", "status": {"type": "active"}}}
        assert method == "thread/unsubscribe"
        return {"status": "unsubscribed"}


@pytest.fixture
def server(monkeypatch):
    fake = Fixture()
    monkeypatch.setattr(native, "connect", fake.connect)
    return fake


async def test_no_dormant_resume_or_hidden_threads(server):
    assert await Codex.sessions() == [{"thread": "t", "status": "active"}]
    for name in ("ephemeral", "historical"):
        with pytest.raises(NativeError, match="loaded"):
            async with Codex.attach(name):
                pytest.fail("Unexpected attach")
    server.current_id = None
    with pytest.raises(NativeError, match="active"):
        async with Codex.attach("t", current_turn=True):
            pytest.fail("Unexpected attach")
    assert not server.calls


@pytest.mark.parametrize("rollover", [False, True])
async def test_snapshot_race(server, rollover):
    server.transition = rollover
    async with Codex.attach("t") as session:
        assert len(session.authority.executions) == 1
        work = session.turn.execution
        assert not work.modes
        assert work.events[-1]["data"]["outcome"] == "failed"
        assert "private" not in str(work.events)
        notify(server, "turn/completed", server.current_id, status="completed")
        assert work.state == "completed"
        notify(server, "turn/started", "next")
        assert session.turn.execution.ref != work.ref
    assert server.calls == ["thread/resume", "thread/unsubscribe"]


async def test_pinned_turn_and_no_follow_on_rollover(server):
    async with Codex.attach("t", current_turn=True) as session:
        notify(server, "turn/completed", status="completed")
        notify(server, "turn/started", "two")
        assert len(session.authority.executions) == 1 and session.turn is None
    server.transition = True
    with pytest.raises(NativeError, match="ended"):
        async with Codex.attach("t", current_turn=True):
            pytest.fail("Changed target")
    assert server.calls[-1] == "thread/unsubscribe"


async def test_session_scope_does_not_imply_control():
    session = Codex.bind("t", turn_id="one")
    work = session.turn.execution
    grant = Grant(
        {"discover", "observe.status", "observe.events", "context.follow", "message.send"}
    )
    await dispatch(
        session.authority,
        grant,
        "messages.send",
        {
            "target": session.agent.wire(),
            "context": session.context.wire(),
            "id": str(uuid4()),
            "text": "for host only",
        },
    )
    assert (await session.inbox.receive()).text == "for host only"
    assert not work.receipts and work.cursor == 1
    with pytest.raises(RpcError):
        await dispatch(
            session.authority,
            grant,
            "intervention.submit",
            {
                "target": work.ref.wire(),
                "id": str(uuid4()),
                "mode": "interrupt",
            },
        )


async def test_approval_is_never_answered_and_broken_stream_fails_closed():
    class Socket:
        def __init__(self):
            self.called = asyncio.Event()
            self.sent = []

        async def send(self, packet):
            self.sent.append(packet)
            self.called.set()

        async def __aiter__(self):
            await self.called.wait()
            yield '{"id":"1","method":"item/commandExecution/requestApproval","params":{}}'
            yield '{"method":"thread/status/changed","params":{}}'
            yield "corrupt"

    ws = Socket()
    client = native.AppServer(ws)
    seen = []
    client.notify = lambda m, p: seen.append(m)
    with pytest.raises(NativeError, match="lost"):
        await client.rpc("request", {})
    assert len(ws.sent) == 1 and seen == ["thread/status/changed"]
    assert not client._pending
