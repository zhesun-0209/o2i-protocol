"""Opt in with O2I_TEST_CLAUDE=1. Route the SDK and CLI to a local Messages fixture."""

import asyncio
import json
import os
import shutil
from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pytest

from o2i import Authority, Grant, LocalDirectory, connect_local, new_token, serve_local
from o2i.adapters import ClaudeResponse
from o2i.reviewer import Reviewer

pytestmark = pytest.mark.skipif(
    os.environ.get("O2I_TEST_CLAUDE") != "1",
    reason="set O2I_TEST_CLAUDE=1 to run the Claude Agent SDK with a local CLI",
)


@asynccontextmanager
async def loopback_client(tmp_path, *, max_turns=1, first_tool=None, followup=None, **options):
    from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

    cli = shutil.which("claude")
    assert cli, "Install Claude Code before opting into the CLI test"
    started, release = asyncio.Event(), asyncio.Event()
    inputs = []

    async def messages(reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            if not headers.startswith(b"POST /v1/messages"):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            for line in headers.lower().splitlines():
                if line.startswith(b"content-length:"):
                    body = await reader.readexactly(int(line.partition(b":")[2]))
                    inputs.append(json.loads(body)["messages"])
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
            tool = first_tool if len(inputs) == 1 else None
            block = tool or {"type": "text", "text": ""}
            send("content_block_start", index=0, content_block=block)
            await writer.drain()
            started.set()
            await release.wait()
            if not tool and followup is not None:
                await followup.wait()
            delta = (
                {"type": "input_json_delta", "partial_json": "{}"}
                if tool
                else {"type": "text_delta", "text": "fixture"}
            )
            send("content_block_delta", index=0, delta=delta)
            send("content_block_stop", index=0)
            send(
                "message_delta",
                delta={"stop_reason": "tool_use" if tool else "end_turn", "stop_sequence": None},
                usage={"output_tokens": 1},
            )
            send("message_stop")
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async with (
        asyncio.timeout(25),
        await asyncio.start_server(messages, "127.0.0.1", 0) as http,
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
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "NO_PROXY": "127.0.0.1,localhost",
            "HTTP_PROXY": "http://127.0.0.1:1",
            "HTTPS_PROXY": "http://127.0.0.1:1",
        }
        if first_tool is None:
            env["CLAUDE_CODE_SIMPLE"] = "1"  # Simple mode skips SDK hooks on the tested CLI.
        with patch.dict(os.environ, env, clear=True):
            config = ClaudeAgentOptions(
                cwd=tmp_path,
                cli_path=cli,
                settings="{}",
                setting_sources=[],
                tools=[],
                max_turns=max_turns,
                extra_args={"replay-user-messages": None, "no-session-persistence": None},
                system_prompt="Fixture",
                model="claude-sonnet-4-5",
                **options,
            )
            async with ClaudeSDKClient(options=config) as client:
                try:
                    yield client, started, release, inputs
                finally:
                    release.set()
                    if followup is not None:
                        followup.set()


@pytest.mark.parametrize("interrupt", [False, True])
async def test_claude_native_response(tmp_path, interrupt):
    from claude_agent_sdk import ResultMessage

    authority = Authority()
    token = new_token()
    grants = {token: Grant({"intervene.interrupt", "observe.status"})}
    with TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            loopback_client(tmp_path) as (client, started, release, _),
            serve_local(authority, grants, directory=directory),
            connect_local(Authority(), authority.id, token, directory=directory) as remote,
        ):
            if not interrupt:
                release.set()
            await client.query("fixture")
            binding = ClaudeResponse(authority, exclusive_client=client if interrupt else None)
            ref = binding.execution.ref

            async def receive():
                async for message in client.receive_response():
                    if isinstance(message, ResultMessage):
                        binding.result(message)

            async with asyncio.TaskGroup() as group:
                group.create_task(receive())
                await started.wait()
                if interrupt:
                    submitted = await remote.interrupt(ref)
                    receipt = await remote.wait_receipt(ref, submitted["id"])
                    assert receipt["evidence"][-1]["stage"] == "interrupted"
            state = (await remote.status(ref))["state"]
            assert state == ("interrupted" if interrupt else "completed")


async def prompt(uid):
    yield {
        "type": "user",
        "uuid": uid,
        "message": {"role": "user", "content": f"fixture-{uid}"},
        "parent_tool_use_id": None,
    }


async def test_claude_reviewer_on_failed_tool(tmp_path):
    import claude_agent_sdk as sdk

    name = "mcp__fixture__fail"
    call_id, marker = "toolu_" + uuid4().hex, "private-" + uuid4().hex
    calls = []

    @sdk.tool("fail", "Fail once", {})
    async def fail(_):
        calls.append(True)
        return {"is_error": True, "content": [{"type": "text", "text": marker}]}

    owner = Authority()
    recipient = owner.agent("maintainer")
    box = owner.inbox(recipient)
    binding = ClaudeResponse(owner)
    ref = binding.execution.ref
    # The peer is authorized to steer, but this native stream cannot target a turn.
    grant = Grant(
        {
            "observe.status",
            "observe.events",
            "intervene.steer",
            "message.send",
            "message.send_unscoped",
        },
        resources={ref, recipient},
    )
    followup = asyncio.Event()
    token = new_token()
    with TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        async with (
            loopback_client(
                tmp_path,
                max_turns=2,
                first_tool={"type": "tool_use", "id": call_id, "name": name, "input": {}},
                followup=followup,
                mcp_servers={"fixture": sdk.create_sdk_mcp_server("fixture", tools=[fail])},
                strict_mcp_config=True,
                permission_mode="dontAsk",
                allowed_tools=[name],
            ) as (client, _, release, inputs),
            serve_local(owner, {token: grant}, directory=directory),
            connect_local(Authority(), owner.id, token, directory=directory) as remote,
        ):
            reviewer = Reviewer(remote, ref, notify=recipient)
            await client.query("fixture")
            release.set()
            async for message in client.receive_response():
                if isinstance(message, sdk.ResultMessage):
                    binding.result(message)
                elif (
                    isinstance(message, (sdk.AssistantMessage, sdk.UserMessage))
                    and not message.parent_tool_use_id
                ):
                    for block in message.content:
                        if isinstance(block, (sdk.ToolUseBlock, sdk.ToolResultBlock)):
                            binding.block(block)
                        if isinstance(block, sdk.ToolResultBlock) and block.tool_use_id == call_id:
                            assert calls == [True] and block.is_error is True
                            (decision,) = await reviewer.review()
                            assert decision["action"] == "message"
                            letter = await box.receive()
                            assert letter.id == decision["id"]
                            assert not binding.execution.receipts
                            followup.set()
            assert followup.is_set() and len(inputs) == 2
            assert marker in json.dumps(inputs[1])
            assert letter.text not in json.dumps(inputs)
            assert binding.execution.state == "completed"
            events = [event async for event in remote.events(ref)]
            assert all(secret not in str(events) for secret in (name, marker, call_id))
            assert await reviewer.review() == []


async def test_queued_input_can_outlive_the_response(tmp_path):
    """A completed streaming write during E1 can become a fresh E2 prompt."""
    from claude_agent_sdk import ResultMessage, UserMessage

    def latest(requests):
        return [(batch[-1]["role"], batch[-1]["content"][0]["text"]) for batch in requests]

    first, second = str(uuid4()), str(uuid4())
    async with loopback_client(tmp_path, max_turns=None) as (client, started, release, inputs):
        await client.query(prompt(first))
        binding = ClaudeResponse(Authority())
        assert not binding.execution.modes
        await started.wait()
        # Deliberately bypass the read-only binding to probe native semantics.
        # The server cannot finish E1 until after this second write succeeds.
        await client.query(prompt(second))
        assert latest(inputs) == [("user", f"fixture-{first}")]
        release.set()

        echoes, results = [], []
        async for message in client.receive_messages():
            if isinstance(message, UserMessage):
                echoes.append(message.uuid)
            if isinstance(message, ResultMessage):
                assert not message.is_error
                if not results:
                    binding.result(message)
                    assert binding.execution.state == "completed"
                    assert message.user_message_uuids == [first]
                results.append(message.user_message_uuids)
                if len(results) == 2:
                    break
        assert echoes == [first, second]
        assert results == [[first], [second]]
        assert latest(inputs) == [("user", f"fixture-{uid}") for uid in (first, second)]


@pytest.mark.parametrize("event", ["PostToolUse", "PostToolBatch"])
async def test_hook_context_first_seen_in_next_response(tmp_path, event):
    """Even a hook matched to E1's only tool can put previously unseen text in E2."""
    import claude_agent_sdk as sdk

    name = "mcp__fixture__tick"
    call_id, marker = "toolu_" + uuid4().hex, "context-" + uuid4().hex
    returned = []

    @sdk.tool("tick", "Return a constant", {})
    async def tick(_):
        return {"content": [{"type": "text", "text": "ok"}]}

    async def add_once(data, _id, _context):
        calls = data["tool_calls"] if event == "PostToolBatch" else [data]
        targets = [(c.get("tool_name"), c.get("tool_use_id")) for c in calls]
        if returned or targets != [(name, call_id)]:
            return {}
        returned.append(data["hook_event_name"])
        return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": marker}}

    async with loopback_client(
        tmp_path,
        max_turns=1,
        first_tool={"type": "tool_use", "id": call_id, "name": name, "input": {}},
        mcp_servers={"fixture": sdk.create_sdk_mcp_server("fixture", tools=[tick])},
        strict_mcp_config=True,
        permission_mode="dontAsk",
        allowed_tools=[name],
        hooks={event: [sdk.HookMatcher(hooks=[add_once])]},
    ) as (client, _, release, inputs):
        release.set()
        for number, reason in enumerate(("max_turns", "completed"), 1):
            uid = str(uuid4())
            await client.query(prompt(uid))
            messages = [item async for item in client.receive_response()]
            result = messages[-1]
            assert isinstance(result, sdk.ResultMessage) and result.user_message_uuids == [uid]
            assert result.terminal_reason == reason
            assert returned == [event] and len(inputs) == number
            echoes = [m.content for m in messages if isinstance(m, sdk.UserMessage)]
            assert echoes and marker not in str(echoes)
            if number == 1:
                assert marker not in json.dumps(inputs[0])

        hits = [
            (message["role"], block["type"], block.get("tool_use_id"))
            for message in inputs[1]
            for block in message["content"]
            if marker in json.dumps(block)
        ]
        assert json.dumps(inputs[1]).count(marker) == 1
        assert hits == [("user", "tool_result", call_id)]
