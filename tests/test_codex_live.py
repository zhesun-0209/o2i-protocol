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

pytestmark = pytest.mark.skipif(
    os.environ.get("O2I_TEST_CODEX") != "1",
    reason="set O2I_TEST_CODEX=1 to run the local Codex CLI",
)


async def test_codex_native_steer_and_interrupt(tmp_path):
    with TemporaryDirectory(dir="/tmp") as path:
        await run_codex(tmp_path, LocalDirectory(path))


async def run_codex(tmp_path, directory):
    codex = shutil.which("codex")
    assert codex, "Install codex before opting into the CLI test"
    started, release = asyncio.Event(), asyncio.Event()

    async def responses(reader, writer):
        # Hold the first model request open so an intervention can race with it.
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            if not headers.startswith(b"POST /v1/responses "):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            for line in headers.lower().splitlines():
                if line.startswith(b"content-length:"):
                    await reader.readexactly(int(line.partition(b":")[2]))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
            )

            def send(event, **payload):
                frame = json.dumps({"type": event, **payload})
                writer.write(f"data: {frame}\n\n".encode())

            rid = "resp_" + uuid4().hex
            send("response.created", response={"id": rid, "status": "in_progress"})
            await writer.drain()
            started.set()
            await release.wait()
            send(
                "response.output_item.done",
                item={
                    "id": "msg_" + rid,
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "fixture"}],
                },
            )
            send("response.completed", response={"id": rid, "status": "completed"})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass  # An interrupt may already have closed the HTTP stream.
        finally:
            writer.close()

    authority = Authority()
    token = new_token()
    grant = Grant({"intervene.steer", "intervene.interrupt", "observe.status", "respond.input"})
    async with (
        asyncio.timeout(25),
        await asyncio.start_server(responses, "127.0.0.1", 0) as http,
        serve_local(authority, {token: grant}, directory=directory),
        connect_local(Authority(), authority.id, token, directory=directory) as remote,
    ):
        port = http.sockets[0].getsockname()[1]
        env = {
            "HOME": str(tmp_path),
            "CODEX_HOME": str(tmp_path),
            "TMPDIR": str(tmp_path),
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

        async def read():
            async for line in proc.stdout:
                frame = json.loads(line)
                if "id" in frame:
                    waiting.pop(frame["id"]).set_result(frame)
                elif turn is not None:
                    turn.notify(frame["method"], frame.get("params", {}))

        async def rpc(method, params):
            key = str(uuid4())
            result = waiting[key] = asyncio.get_running_loop().create_future()
            msg = {"id": key, "method": method, "params": params}
            proc.stdin.write(json.dumps(msg).encode() + b"\n")
            frame = await result
            assert "result" in frame, frame.get("error")
            return frame["result"]

        pump = asyncio.create_task(read())
        try:
            await rpc("initialize", {"clientInfo": {"name": "o2i_test", "version": "0.2.0"}})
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
            for mode in ("steer", "response", "interrupt"):
                started.clear()
                release.clear()
                data = await rpc(
                    "turn/start",
                    {
                        "threadId": thread,
                        "input": [{"type": "text", "text": "fixture"}],
                    },
                )
                turn = CodexTurn(
                    authority,
                    thread_id=thread,
                    turn_id=data["turn"]["id"],
                    context=context,
                    rpc=rpc,
                )
                await started.wait()
                ref = turn.execution.ref
                if mode == "response":
                    key = turn.invite("Units?", recipient=grant.subject)
                    answer = await remote.respond(ref, key, "Celsius")
                    initial = answer["receipt"]
                    ack = await remote.response_receipt(ref, key, after=1, wait_ms=5000)
                    assert ack["evidence"][-1]["stage"] in ("acknowledged", "delivered")
                    release.set()
                elif mode == "steer":
                    initial = await remote.steer(ref, "fixture update")
                    ack = await remote.receipt(ref, initial["id"], after=1, wait_ms=5000)
                    assert ack["evidence"][-1]["stage"] in ("acknowledged", "delivered")
                    release.set()
                else:
                    initial = await remote.interrupt(ref)
                if mode == "response":
                    receipt = initial
                    while not receipt["closed"]:
                        receipt = await remote.response_receipt(
                            ref, key, after=len(receipt["evidence"]), wait_ms=5000
                        )
                else:
                    receipt = await remote.wait_receipt(ref, initial["id"])
                release.set()
                stages = [e["stage"] for e in receipt["evidence"]]
                state = (await remote.status(ref))["state"]
                if mode in ("response", "steer"):
                    assert "delivered" in stages and "model_visible" not in stages
                    assert state == "completed"
                else:
                    assert stages[-1] == "interrupted" and state == "interrupted"
        finally:
            release.set()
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
