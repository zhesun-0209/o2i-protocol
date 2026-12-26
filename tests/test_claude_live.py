"""Opt in with O2I_TEST_CLAUDE=1. Route the SDK and CLI to a local Messages fixture."""

import asyncio
import json
import os
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pytest

from o2i import Authority, Grant, LocalDirectory, connect_local, new_token, serve_local
from o2i.adapters import ClaudeResponse

pytestmark = pytest.mark.skipif(
    os.environ.get("O2I_TEST_CLAUDE") != "1",
    reason="set O2I_TEST_CLAUDE=1 to run the Claude Agent SDK with a local CLI",
)


@pytest.mark.parametrize("interrupt", [False, True])
async def test_claude_native_response(tmp_path, interrupt):
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

    cli = shutil.which("claude")
    assert cli, "Install Claude Code before opting into the CLI test"
    started, release = asyncio.Event(), asyncio.Event()
    if not interrupt:
        release.set()

    async def messages(reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            if not headers.startswith(b"POST /v1/messages"):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            for line in headers.lower().splitlines():
                if line.startswith(b"content-length:"):
                    await reader.readexactly(int(line.partition(b":")[2]))
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
            )

            def send(kind, **payload):
                frame = json.dumps({"type": kind, **payload})
                writer.write(f"event: {kind}\ndata: {frame}\n\n".encode())

            send(
                "message_start",
                message={
                    "id": "msg_" + uuid4().hex,
                    "type": "message",
                    "role": "assistant",
                    "content": [],
                    "model": "claude-sonnet-4-5",
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 1, "output_tokens": 0},
                },
            )
            send("content_block_start", index=0, content_block={"type": "text", "text": ""})
            await writer.drain()
            started.set()
            await release.wait()
            send("content_block_delta", index=0, delta={"type": "text_delta", "text": "fixture"})
            send("content_block_stop", index=0)
            send(
                "message_delta",
                delta={"stop_reason": "end_turn", "stop_sequence": None},
                usage={"output_tokens": 1},
            )
            send("message_stop")
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    authority = Authority()
    token = new_token()
    grants = {token: Grant({"intervene.interrupt", "observe.status"})}
    with TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            asyncio.timeout(25),
            await asyncio.start_server(messages, "127.0.0.1", 0) as http,
            serve_local(authority, grants, directory=directory),
            connect_local(Authority(), authority.id, token, directory=directory) as remote,
        ):
            port = http.sockets[0].getsockname()[1]
            env = {
                "PATH": os.environ["PATH"],
                "HOME": str(tmp_path),
                "TMPDIR": str(tmp_path),
                "CLAUDE_CONFIG_DIR": str(tmp_path),
                "USER": "fixture",
                "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}",
                "ANTHROPIC_API_KEY": "local-fixture",
                "DISABLE_AUTOUPDATER": "1",
                "DISABLE_TELEMETRY": "1",
                "DISABLE_ERROR_REPORTING": "1",
                "CLAUDE_CODE_SIMPLE": "1",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "NO_PROXY": "127.0.0.1,localhost",
                "HTTP_PROXY": "http://127.0.0.1:1",
                "HTTPS_PROXY": "http://127.0.0.1:1",
            }
            with patch.dict(os.environ, env, clear=True):
                options = ClaudeAgentOptions(
                    cwd=tmp_path,
                    cli_path=cli,
                    settings="{}",
                    setting_sources=[],
                    tools=[],
                    max_turns=1,
                    system_prompt="Fixture",
                    model="claude-sonnet-4-5",
                )
                async with ClaudeSDKClient(options=options) as client:
                    await client.query("fixture")
                    binding = ClaudeResponse(
                        authority, exclusive_client=client if interrupt else None
                    )
                    ref = binding.execution.ref

                    async def receive():
                        async for message in client.receive_response():
                            if isinstance(message, ResultMessage):
                                binding.result(message)

                    try:
                        async with asyncio.TaskGroup() as group:
                            group.create_task(receive())
                            await started.wait()
                            if interrupt:
                                submitted = await remote.interrupt(ref)
                                receipt = await remote.wait_receipt(ref, submitted["id"])
                                assert receipt["evidence"][-1]["stage"] == "interrupted"
                    finally:
                        release.set()
                    state = (await remote.status(ref))["state"]
                    assert state == ("interrupted" if interrupt else "completed")
