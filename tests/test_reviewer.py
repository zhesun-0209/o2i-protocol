"""One external reviewer policy, no private harness data or live provider required."""

import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from o2i import Authority, Grant, LocalDirectory, Remote, RpcError, new_token, serve_local
from o2i.protocol import dispatch
from o2i.reviewer import Reviewer
from o2i.runtime import GAP, LIMIT

READ = {"observe.status", "observe.events"}


class Loopback:
    """Exercise real authorization, pagination and receipts without networking."""

    def __init__(self, host, scopes):
        self.host = host
        self.grant = Grant(scopes, subject="reviewer")

    async def call(self, method, params):
        return await dispatch(self.host, self.grant, method, params)


def fixture(*, scopes=(), retention=512):
    host = Authority(retention=retention)
    sent = []

    async def apply(work, key, mode, text):
        sent.append(text)
        work.report(key, "delivered")

    work = host.start(observations=("operations", "progress"), modes=["steer"], handler=apply)
    remote = Remote(Loopback(host, READ.union(scopes)), host.id)
    return remote, work, sent


async def test_artifact_permission_and_decision_callback():
    evidence = "Approved test report"
    seen = []

    async def consider(event, proof):
        seen.append((event["data"]["kind"], proof))
        return "Check the result"

    remote, w, sent = fixture(scopes={"intervene.steer", "observe.artifacts"})
    w.publish("result", evidence)
    w.operation("a", "execute", "ended", outcome="failed", artifact="result")
    restricted = Remote(Loopback(remote.peer.host, READ | {"intervene.steer"}), remote.authority)
    (denied,) = await Reviewer(restricted, w.ref, decide=consider).review()
    assert denied["action"] == "observe" and not seen
    reviewer = Reviewer(remote, w.ref, decide=consider)
    (row,) = await reviewer.review()
    assert row["action"] == "steer" and evidence not in str(row)
    assert seen == [("execute", evidence)]
    await asyncio.sleep(0)
    assert sent == ["Check the result"]
    assert (await remote.receipt(w.ref, row["id"]))["evidence"][-1]["stage"] == "delivered"


async def test_silence_and_deny_and_unknown_are_not_failures():
    remote, w, sent = fixture(scopes={"intervene.steer"})
    called = []

    async def silence(event, proof):
        called.append(event["seq"])

    r = Reviewer(remote, w.ref, decide=silence)
    w.progress("This failed")
    w.operation("x", "other", "ended", outcome="unknown")
    w.operation("y", "other", "ended", outcome="denied")
    (row,) = await r.review()
    assert row["action"] == "observe" and not called
    w.operation("z", "other", "ended", outcome="failed")
    (row,) = await r.review()
    assert row["action"] == "observe" and called == [w.cursor]
    assert not w.receipts and not sent


@pytest.mark.parametrize("change", ["progress", "terminal"])
async def test_state_changes_while_reviewing(change):
    remote, w, sent = fixture(scopes={"intervene.steer"})

    async def decide(event, proof):
        if change == "terminal":
            w.finish()
            remote.peer.host.start(observations=["operations"])
        else:
            w.progress("Corrected")
        return "Should not reach the runtime"

    r = Reviewer(remote, w.ref, decide=decide)
    w.operation("x", "execute", "ended", outcome="failed")
    (row,) = await r.review()
    assert row["action"] == "stale"
    assert await r.review() == []
    assert r.closed == (change == "terminal")
    assert not w.receipts and not sent


async def test_pagination_and_concurrent_calls_no_storm():
    remote, w, sent = fixture(scopes={"intervene.steer"})
    r = Reviewer(remote, w.ref)
    for n in range(73):
        w.operation(str(n), "read", "ended", outcome="failed")
    first, second = await asyncio.gather(r.review(), r.review())
    assert not second and len(first) == 73 and r.cursor == 74
    assert [row["action"] for row in first].count("steer") == 1
    assert first[-1]["operation_id"] == "72"
    w.operation("next", "read", "ended", outcome="failed")
    assert (await r.review())[0]["action"] == "observe"
    await asyncio.sleep(0)
    assert len(sent) == 1


async def test_retention_gap_is_explicit():
    remote, w, sent = fixture(scopes={"intervene.steer"}, retention=1)
    w.operation("x", "execute", "ended", outcome="failed")
    with pytest.raises(RpcError) as error:
        await Reviewer(remote, w.ref).review()
    assert error.value.code == GAP
    assert not sent and not w.receipts


@pytest.mark.parametrize("route", ["steer", "message"])
@pytest.mark.parametrize("lost", ["before", "after", "rejected"])
async def test_ambiguous_delivery_never_falls_through_to_a_new_action(route, lost):
    scopes = {"message.send", "message.send_unscoped"}
    if route == "steer":
        scopes.add("intervene.steer")
    remote, w, sent = fixture(scopes=scopes)
    host = remote.peer.host
    target = host.agent("Maintainer")
    inbox = host.inbox(target)
    r = Reviewer(remote, w.ref, notify=target)
    call = remote.peer.call

    async def unreliable(method, params):
        if method in ("intervention.submit", "messages.send"):
            if lost == "rejected":
                raise RpcError(LIMIT, "Full")
            if lost == "after":
                await call(method, params)
            raise ConnectionError("test loss")
        return await call(method, params)

    remote.peer.call = unreliable
    w.operation("x", "execute", "ended", outcome="failed")
    (row,) = await r.review()
    assert row["action"] == ("rejected" if lost == "rejected" else "unknown")
    assert r.action_id == row["id"]
    remote.peer = Loopback(host, READ | {"message.send", "message.send_unscoped"})
    w.operation("y", "execute", "ended", outcome="failed")
    assert (await r.review())[0]["action"] == "observe"
    assert r.cursor == w.cursor
    await asyncio.sleep(0)
    assert len(sent) == int(route == "steer" and lost == "after")
    assert len(inbox.items) == int(route == "message" and lost == "after")


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), "observe"),
        (("--steer",), "steer"),
        (("--notify", "maintainer", "--context", "c"), "message"),
    ],
)
async def test_independent_reviewer_process(args, expected):
    remote, w, sent = fixture()
    host = remote.peer.host
    c = host.context("Review", id="c")
    a = host.agent("Maintainer", id="maintainer")
    box = host.inbox(a, context=c)
    token = new_token()
    grant = Grant(READ | {"intervene.steer", "message.send"}, resources={a, c, w.ref})
    w.operation("x", "execute", "ended", outcome="failed")
    with TemporaryDirectory(dir="/tmp") as folder:
        async with serve_local(host, {token: grant}, directory=LocalDirectory(folder)):
            env = {
                **os.environ,
                "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                "O2I_TOKEN": token,
            }
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-B",
                "-m",
                "o2i",
                "review",
                host.id,
                w.ref.id,
                "--directory",
                folder,
                "--once",
                *args,
                env=env,
                stdout=-1,
                stderr=-1,
            )
            try:
                out, err = await asyncio.wait_for(proc.communicate(), 10)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            assert proc.returncode == 0, err
            assert token not in out.decode() and json.loads(out)["action"] == expected
    assert len(sent) == int(expected == "steer")
    assert len(box.items) == int(expected == "message")
