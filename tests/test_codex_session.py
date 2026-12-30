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


async def test_concurrent_publishers_and_revocation():
    from tempfile import TemporaryDirectory

    from o2i import Authority, LocalDirectory, connect_local, new_token

    a, b = Codex.bind("a", turn_id="a1"), Codex.bind("b", turn_id="b1")
    read = Grant({"observe.status", "observe.events", "discover"})
    key_a, key_b = new_token(), new_token()
    with TemporaryDirectory(dir="/tmp") as root:
        d = LocalDirectory(root)
        ta = asyncio.create_task(a.serve({key_a: read}, directory=d))
        tb = asyncio.create_task(b.serve({key_b: read}, directory=d))
        try:
            async with (
                asyncio.timeout(5),
                connect_local(Authority(), a.authority.id, key_a, directory=d) as pa,
                connect_local(Authority(), b.authority.id, key_b, directory=d) as pb,
            ):
                with pytest.raises(RpcError):
                    async with connect_local(Authority(), a.authority.id, key_b, directory=d):
                        pytest.fail("A different binding's token was accepted")
                ref = a.turn.execution.ref
                with pytest.raises(RpcError):
                    await pb.status(ref)
                waiting = asyncio.create_task(pa.read(ref, after=1, wait_ms=15000))
                approval = asyncio.create_task(a.turn.execution.ask("approval", "Permit?"))
                await asyncio.sleep(0.02)
                a.notify("thread/closed", {"threadId": "a"})
                with pytest.raises(NativeError, match="lost"):
                    await ta
                with pytest.raises(ConnectionError):
                    await waiting
                with pytest.raises(RuntimeError, match="detached"):
                    await approval
                assert [v.authority for v in d.discover()] == [b.authority.id]
                assert (await pb.status(b.turn.execution.ref))["state"] == "active"
                replacement = Codex.bind("a", turn_id="a1")
                assert replacement.turn.execution.ref.authority != ref.authority
                replacement.detach()
        finally:
            a.detach()
            b.detach()
            await asyncio.gather(ta, tb, return_exceptions=True)
        assert not list(d.path.iterdir())


async def test_context_reviewer_reconnects_without_second_action():
    import json
    import os
    import sys
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from o2i import LocalDirectory, new_token, serve_local

    calls = []

    async def rpc(method, p):
        calls.append(p["expectedTurnId"])
        return {"turnId": p["expectedTurnId"]}

    host = Codex.bind("a", turn_id="one", rpc=rpc)
    token = new_token()
    grant = Grant({"observe.events", "observe.status", "intervene.steer", "context.follow"})
    with TemporaryDirectory(dir="/tmp") as folder:
        async with (
            asyncio.timeout(10),
            serve_local(host.authority, {token: grant}, directory=LocalDirectory(folder)) as server,
        ):
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-B",
                "-m",
                "o2i",
                "review",
                host.authority.id,
                "--directory",
                folder,
                "--follow",
                host.context.id,
                "--steer",
                "--retries",
                "1",
                env={
                    **os.environ,
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                    "O2I_TOKEN": token,
                },
                stdout=-1,
                stderr=-1,
            )

            async def line():
                return json.loads(await proc.stdout.readline())

            try:
                assert (await line())["index"] == 0
                first = host.turn.execution
                first.operation("first", "execute", "ended", outcome="failed")
                assert (await line())["action"] == "steer"
                link = next(iter(server.links))
                await link.peer.close()
                while not any(p is not link for p in server.links):
                    await asyncio.sleep(0.01)
                first.operation("second", "execute", "ended", outcome="failed")
                assert (await line())["action"] == "observe"
                notify(host, "turn/completed", thread="a", status="completed")
                assert (await line())["closed"]
                notify(host, "turn/started", turn="two", thread="a")
                assert (await line())["index"] == 1
                host.turn.execution.operation("other", "execute", "ended", outcome="failed")
                assert (await line())["action"] == "steer"
                assert calls == ["one", "two"]
            finally:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()


async def test_managed_start_owns_one_request(monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()

    class Client:
        async def rpc(self, method, params):
            if method == "thread/start":
                return {"thread": {"id": "t"}}
            assert method == "turn/start"
            entered.set()
            await release.wait()
            notify(self, "turn/started")
            return {"turn": {"id": "one"}}

    @asynccontextmanager
    async def launch(path, cwd):
        yield Client()

    monkeypatch.setattr(native, "launched", launch)
    async with Codex.launch() as managed:
        first = asyncio.create_task(managed.start("first"))
        await asyncio.wait_for(entered.wait(), 1)
        with pytest.raises(NativeError):
            await managed.start("raced")
        release.set()
        await first
        assert len(managed.authority.executions) == 1
