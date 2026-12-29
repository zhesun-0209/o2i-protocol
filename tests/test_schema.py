"""Validate the published examples and a complete SDK conversation."""

import asyncio
import json
import os
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator

from o2i import wire
from o2i.connection import connect_local, new_token, serve_local
from o2i.discovery import LocalDirectory
from o2i.model import SCOPES, VERSION, Grant
from o2i.runtime import Authority

SPEC = Path(__file__).resolve().parents[1] / "spec"
SCHEMA = json.loads((SPEC / "schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
RESULTS = {
    "hello": "helloResult",
    "resources.list": "resourcePage",
    "context.follow": "membersPage",
    "execution.get": "snapshot",
    "events.read": "eventPage",
    "intervention.submit": "receipt",
    "intervention.get": "receipt",
    "artifacts.list": "artifactPage",
    "artifacts.read": "artifact",
    "messages.send": "messageAccepted",
    "requests.list": "pendingPage",
    "requests.respond": "resolved",
    "requests.receipt": "responseReceipt",
}


def validate_frames(frames):
    # A single JSON-RPC response carries no method. Recover it from the request.
    pending = {}
    seen = set()
    for frame in frames:
        VALIDATOR.validate(frame)
        key = frame["id"]
        if "method" in frame:
            assert key not in pending
            pending[key] = frame["method"]
            seen.add(frame["method"])
        elif key is not None:
            method = pending.pop(key)
            if "result" in frame:
                shape = SCHEMA["$defs"][RESULTS[method]]
                assert not list(VALIDATOR.descend(frame["result"], shape)), frame
    assert not pending
    assert seen == set(RESULTS)


def test_wire_and_package_version():
    package = tomllib.loads((SPEC.parent / "pyproject.toml").read_text(encoding="utf-8"))
    assert package["project"]["version"].rsplit(".", 1)[0] == VERSION
    assert SCHEMA["$defs"]["hello"]["properties"]["version"]["const"] == VERSION
    assert SCHEMA["$defs"]["helloResult"]["properties"]["version"]["const"] == VERSION
    assert (SPEC / "README.md").read_text(encoding="utf-8").splitlines()[0].endswith(" " + VERSION)


def test_examples():
    Draft202012Validator.check_schema(SCHEMA)
    vectors = json.loads((SPEC / "vectors.json").read_text(encoding="utf-8"))
    validate_frames(vectors["valid"])
    for frame in vectors["invalid"]:
        assert not VALIDATOR.is_valid(frame), frame


@pytest.mark.parametrize(
    "event,data",
    [
        ("operation.requested", {"kind": "read", "operation_id": "op", "text": "private"}),
        ("operation.started", {"kind": "search"}),
        ("operation.finished", {"kind": "read", "operation_id": "op"}),
        ("operation.ended", {"kind": "read", "operation_id": "op", "outcome": "done"}),
        ("progress.updated", {"text": ""}),
        ("progress.private", {"text": "not a standard event"}),
        ("progress.updated", {"text": "x" * 2049}),
    ],
)
def test_standard_events_cannot_bypass_validation_as_custom(event, data):
    validate = VALIDATOR.evolve(schema=SCHEMA["$defs"]["event"])
    frame = {"seq": 2, "at": "2026-01-01T00:00:00Z", "type": event, "data": data}
    assert not validate.is_valid(frame)
    assert validate.is_valid({**frame, "type": "custom.event"})


@pytest.mark.skipif(os.name != "posix", reason="local Unix socket binding")
async def test_previous_version_rejected_before_grant():
    host, token = Authority(), new_token()
    with TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with serve_local(host, {token: Grant(SCOPES)}, directory=directory) as server:
            reader, writer = await asyncio.open_unix_connection(directory.socket_path(host.id))
            try:
                params = {
                    "version": "0.2",
                    "target": host.id,
                    "token": token,
                    "authority": str(uuid4()),
                }
                frame = {"jsonrpc": "2.0", "id": "old", "method": "hello", "params": params}
                writer.write(json.dumps(frame).encode() + b"\n")
                await writer.drain()
                reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
                assert reply["error"]["code"] == -32000
                assert not server.links
            finally:
                writer.close()
                await writer.wait_closed()


@pytest.mark.skipif(os.name != "posix", reason="local Unix socket binding")
async def test_live_frames(monkeypatch):
    frames = []
    encode = wire._encode

    def capture(obj):
        encoded = encode(obj)
        frames.append(json.loads(encoded))
        return encoded

    monkeypatch.setattr(wire, "_encode", capture)

    async def handle(work, key, mode, text):
        work.report(key, "acknowledged")
        if mode in ("steer", "response"):
            work.report(key, "delivered")
            work.report(key, "model_visible")
        else:
            work.finish("interrupted")

    host = Authority(retention=5)
    context = host.context("Review")
    agent = host.agent("Reviewer")
    box = host.inbox(agent, context=context)
    work = host.start(
        agent,
        context,
        handler=handle,
        modes=("steer", "interrupt"),
        observations=("operations", "progress"),
    )
    work.emit("activity", {"step": "testing"})
    work.progress("Verifying the change")
    work.operation("t1", "execute", "requested")
    work.operation("t1", "execute", "started")
    work.publish("report", "Three tests passed.")
    token = new_token()
    user = Grant(SCOPES)
    with TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            serve_local(host, {token: user}, directory=directory),
            connect_local(Authority(), host.id, token, directory=directory) as remote,
        ):
            for kind in ("agent", "context", "execution"):
                await remote.resources(kind)
            await remote.call("context.follow", target=context.wire())
            snapshot = await remote.status(work.ref)
            assert snapshot["open_operations"] == [
                {"operation_id": "t1", "kind": "execute", "phase": "started"}
            ]
            assert not snapshot["operations_truncated"]
            assert snapshot["progress"]["text"] == "Verifying the change"
            assert (await remote.read(work.ref))["cursor"] == snapshot["cursor"]
            work.operation("t1", "execute", "ended", outcome="succeeded", artifact="report")
            page = await remote.read(work.ref, after=snapshot["cursor"])
            assert page["items"][0]["data"]["artifact"] == "report"
            key = str(uuid4())
            ack = await remote.send_message(agent, "Review complete", id=key, context=context)
            assert ack == {"target": agent.wire(), "id": key, "accepted": True}
            assert (await asyncio.wait_for(box.receive(), 2)).id == key
            await remote.artifacts(work.ref)
            await remote.artifact(work.ref, "report")
            for kind, answer in [("input", "Tests"), ("approval", False)]:
                pending = asyncio.create_task(work.ask(kind, "Proceed?"))
                await asyncio.sleep(0)
                (request,) = await remote.requests(work.ref)
                await remote.respond(work.ref, request["id"], answer)
                assert await pending == answer
            rid = work.invite("Units?", recipient=user.subject, handler=handle)
            assert (await remote.requests(work.ref))[0]["blocking"] is False
            assert not (
                await remote.call("requests.list", target=work.ref.wire(), after=rid, wait_ms=1)
            )["items"]
            await remote.respond(work.ref, rid, "Celsius")
            await remote.response_receipt(work.ref, rid, after=1, wait_ms=500)
            steer = await remote.steer(work.ref, "Check tests")
            await remote.wait_receipt(work.ref, steer["id"])
            stop = await remote.interrupt(work.ref)
            await remote.wait_receipt(work.ref, stop["id"])
            await remote.status(work.ref)
            await remote.read(work.ref, after=page["cursor"])
            with pytest.raises(wire.RpcError, match="Event gap"):
                await remote.read(work.ref)
            with pytest.raises(wire.RpcError):
                await remote.interrupt(work.ref)
    validate_frames(frames)
