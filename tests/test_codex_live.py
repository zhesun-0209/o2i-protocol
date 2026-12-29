"""Opt in with O2I_TEST_CODEX=1. Run a real CLI against a loopback model fixture."""

import asyncio
import json
import os
import shutil
from contextlib import suppress
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest

from o2i import Authority, Grant, LocalDirectory, connect_local, new_token, serve_local
from o2i.adapters import CodexTurn
from o2i.reviewer import Reviewer

pytestmark = pytest.mark.skipif(
    os.environ.get("O2I_TEST_CODEX") != "1",
    reason="set O2I_TEST_CODEX=1 to run the local Codex CLI",
)


@pytest.mark.parametrize("inspect_input", [False, True], ids=["echo-only", "request-witness"])
async def test_codex_native_steer_and_interrupt(tmp_path, inspect_input):
    with TemporaryDirectory(dir="/tmp") as path:
        await run_codex(tmp_path, LocalDirectory(path), inspect_input)


async def test_codex_reviewer_on_failed_command(tmp_path):
    with TemporaryDirectory(dir="/tmp") as path:
        await run_codex(tmp_path, LocalDirectory(path), inspect_input=True, review=True)


def user_inputs(request, thread, turn_id):
    """Extract only user text from the exact CLI request being witnessed."""
    meta = request.get("client_metadata", {})
    if meta.get("thread_id") != thread or meta.get("turn_id") != turn_id:
        return []
    return [
        part["text"]
        for item in request["input"]
        if item.get("type") == "message" and item.get("role") == "user"
        for part in item["content"]
        if part.get("type") == "input_text"
    ]


async def run_codex(tmp_path, directory, inspect_input, *, review=False):
    codex = shutil.which("codex")
    assert codex, "Install codex before opting into the CLI test"
    requests = asyncio.Queue()
    closing = asyncio.Event()
    command = "printf o2i-failure-marker; exit 9"
    tool_call = "call_" + uuid4().hex
    offer_tool = review

    async def responses(reader, writer):
        nonlocal offer_tool
        # Hold each response until the test has inspected the incoming HTTP request.
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            if not headers.startswith(b"POST /v1/responses "):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            body = b""
            for line in headers.lower().splitlines():
                if line.startswith(b"content-length:"):
                    body = await reader.readexactly(int(line.partition(b":")[2]))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
            )

            def send(event, **payload):
                frame = json.dumps({"type": event, **payload})
                writer.write(f"data: {frame}\n\n".encode())

            rid = "resp_" + uuid4().hex
            send("response.created", response={"id": rid, "status": "in_progress"})
            await writer.drain()
            release = asyncio.Event()
            requests.put_nowait((json.loads(body) if inspect_input else None, release))
            if not closing.is_set():
                await release.wait()
            if offer_tool:
                offer_tool = False
                item = {
                    "type": "function_call",
                    "id": "fc_" + rid,
                    "name": "exec_command",
                    "call_id": tool_call,
                    "arguments": json.dumps({"cmd": command, "login": False}),
                }
            else:
                item = {
                    "id": "msg_" + rid,
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "fixture"}],
                }
            send("response.output_item.done", item=item)
            send("response.completed", response={"id": rid, "status": "completed"})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass  # An interrupt may already have closed the HTTP stream.
        finally:
            writer.close()

    authority = Authority()
    token = new_token()
    grant = Grant(
        {
            "intervene.steer",
            "intervene.interrupt",
            "observe.status",
            "observe.events",
            "respond.input",
        }
    )
    async with (
        asyncio.timeout(25),
        await asyncio.start_server(responses, "127.0.0.1", 0) as http,
        serve_local(authority, {token: grant}, directory=directory),
        connect_local(Authority(), authority.id, token, directory=directory) as remote,
    ):
        port = http.sockets[0].getsockname()[1]
        # Linux Codex will not create its helper executables under TMPDIR.
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        env = {
            "HOME": str(tmp_path),
            "CODEX_HOME": str(tmp_path),
            "TMPDIR": str(scratch),
            "PATH": os.environ["PATH"],
            "NO_PROXY": "localhost,127.0.0.1",
            "HTTP_PROXY": "http://127.0.0.1:1",
            "HTTPS_PROXY": "http://127.0.0.1:1",
        }
        proc = await asyncio.create_subprocess_exec(
            codex,
            "app-server",
            "--stdio",
            "-c",
            'model_provider="fixture"',
            "-c",
            'model="fixture"',
            "-c",
            "check_for_update_on_startup=false",
            "-c",
            'model_providers.fixture={name="Fixture",base_url="http://127.0.0.1:'
            + str(port)
            + '/v1",wire_api="responses",requires_openai_auth=false}',
            env=env,
            cwd=tmp_path,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            limit=1024 * 1024,
        )
        waiting = {}
        turn = None
        command_exits = []

        async def read():
            async for line in proc.stdout:
                frame = json.loads(line)
                if "id" in frame:
                    waiting.pop(frame["id"]).set_result(frame)
                elif turn is not None:
                    params = frame.get("params", {})
                    if frame["method"] == "item/completed":
                        item = params["item"]
                        if item["type"] == "commandExecution":
                            command_exits.append(
                                (params["threadId"], params["turnId"], item.get("exitCode"))
                            )
                    turn.notify(frame["method"], params)

        async def rpc(method, params):
            key = str(uuid4())
            result = waiting[key] = asyncio.get_running_loop().create_future()
            msg = {"id": key, "method": method, "params": params}
            proc.stdin.write(json.dumps(msg).encode() + b"\n")
            frame = await result
            assert "result" in frame, frame.get("error")
            return frame["result"]

        pump = asyncio.create_task(read())
        release = None
        try:
            await rpc("initialize", {"clientInfo": {"name": "o2i_test", "version": "0.3.0"}})
            proc.stdin.write(b'{"method":"initialized"}\n')
            data = await rpc(
                "thread/start",
                {
                    "ephemeral": True,
                    "approvalPolicy": "never",
                    "sandbox": "read-only",
                    "cwd": str(tmp_path),
                },
            )
            thread = data["thread"]["id"]
            context = authority.context("scratch")
            previous = None
            for mode in ("review",) if review else ("steer", "response", "interrupt"):
                data = await rpc(
                    "turn/start",
                    {
                        "threadId": thread,
                        "input": [{"type": "text", "text": "fixture"}],
                    },
                )
                turn_id = data["turn"]["id"]
                turn = CodexTurn(
                    authority,
                    thread_id=thread,
                    turn_id=turn_id,
                    context=context,
                    rpc=rpc,
                )
                first, release = await requests.get()
                ref = turn.execution.ref
                if inspect_input and previous:
                    # History persists across turns. Never credit a previous turn
                    # just because the same marker reappears in a new request.
                    old_id, old_marker = previous
                    assert old_marker in user_inputs(first, thread, turn_id)
                    assert not user_inputs(first, thread, old_id)
                if mode == "interrupt":
                    initial = await remote.interrupt(ref)
                    receipt = await remote.wait_receipt(ref, initial["id"])
                    release.set()
                    assert receipt["evidence"][-1]["stage"] == "interrupted"
                    assert (await remote.status(ref))["state"] == "interrupted"
                    continue

                # A fresh nonce generated *after* the first request excludes
                # accidental matches with the prompt, history or a second message.
                marker = f"fixture-{uuid4()}"
                if mode == "review":
                    assert any(t.get("name") == "exec_command" for t in first["tools"])
                    release.set()
                    first, release = await requests.get()
                    assert any(
                        p.get("type") == "function_call_output"
                        and p.get("call_id") == tool_call
                        and "o2i-failure-marker" in json.dumps(p["output"])
                        for p in first["input"]
                    )
                    # The CLI has returned a tool result. Its next model request
                    # stays open while a separate O2I peer inspects this execution.
                    reviewer = Reviewer(remote, ref)
                    async for event in remote.events(ref):
                        if event["type"] == "operation.ended":
                            break
                    assert command_exits == [(thread, turn_id, 9)]
                    assert event["data"]["outcome"] == "failed"
                    (decision,) = await reviewer.review()
                    assert decision["action"] == "steer"
                    assert decision["operation_id"] == event["data"]["operation_id"]
                    key = decision["id"]
                    marker = turn.execution.receipts[key].text
                    poll = remote.receipt
                    initial = await poll(ref, key)
                    mode = "steer"
                elif mode == "response":
                    key = turn.invite("Units?", recipient=grant.subject)
                    initial = (await remote.respond(ref, key, marker))["receipt"]
                    poll = remote.response_receipt
                else:
                    initial = await remote.steer(ref, marker)
                    key = initial["id"]
                    poll = remote.receipt
                assert initial["mode"] == mode and initial["execution"] == ref.wire()
                ack = await poll(ref, key, after=1, wait_ms=5000)
                assert ack["evidence"][-1]["stage"] in ("acknowledged", "delivered")
                release.set()
                next_request, release = await requests.get()
                delivered = ack
                if ack["evidence"][-1]["stage"] == "acknowledged":
                    delivered = await poll(ref, key, after=len(ack["evidence"]), wait_ms=5000)
                assert delivered["evidence"][-1]["stage"] == "delivered"
                assert not delivered["closed"]
                if inspect_input:
                    assert marker not in user_inputs(first, thread, turn_id)
                    assert user_inputs(next_request, thread, turn_id).count(marker) == 1
                    assert not user_inputs(next_request, "unrelated", turn_id)
                    turn.execution.report(key, "model_visible")
                    previous = turn_id, marker
                release.set()
                events = [event async for event in remote.events(ref)]
                assert events[-1]["data"] == {"state": "completed"}
                receipt = await poll(ref, key)
                assert receipt["closed"] and receipt["id"] == key
                assert receipt["evidence"][-1]["stage"] == (
                    "model_visible" if inspect_input else "delivered"
                )
                assert marker not in str((receipt, events))
                if review:
                    assert tool_call not in str(events) and "o2i-failure-marker" not in str(events)
                    assert await reviewer.review() == []
        finally:
            closing.set()
            if release:
                release.set()
            while not requests.empty():
                requests.get_nowait()[1].set()
            proc.stdin.close()
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except TimeoutError:
                proc.kill()
                await proc.wait()
            pump.cancel()
            with suppress(asyncio.CancelledError):
                await pump
