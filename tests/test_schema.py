"""Validate the published examples and a complete SDK conversation."""

import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from jsonschema import Draft202012Validator

from o2i import wire
from o2i.connection import connect_local, new_token, serve_local
from o2i.discovery import LocalDirectory
from o2i.model import SCOPES, Grant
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


def test_examples():
    Draft202012Validator.check_schema(SCHEMA)
    vectors = json.loads((SPEC / "vectors.json").read_text(encoding="utf-8"))
    validate_frames(vectors["valid"])
    for frame in vectors["invalid"]:
        assert not VALIDATOR.is_valid(frame), frame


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

    host = Authority(retention=2)
    context = host.context("Review")
    work = host.start(host.agent("Reviewer"), context, handler=handle, modes=("steer", "interrupt"))
    work.emit("activity", {"step": "testing"})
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
            await remote.status(work.ref)
            await remote.read(work.ref)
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
            await remote.respond(work.ref, rid, "Celsius")
            await remote.response_receipt(work.ref, rid, after=1, wait_ms=500)
            steer = await remote.steer(work.ref, "Check tests")
            await remote.wait_receipt(work.ref, steer["id"])
            stop = await remote.interrupt(work.ref)
            await remote.wait_receipt(work.ref, stop["id"])
            await remote.status(work.ref)
            await remote.read(work.ref, after=2)
            with pytest.raises(wire.RpcError, match="Event gap"):
                await remote.read(work.ref)
            with pytest.raises(wire.RpcError):
                await remote.interrupt(work.ref)
    validate_frames(frames)
