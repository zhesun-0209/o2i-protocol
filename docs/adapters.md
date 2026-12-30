# Connecting a running harness

For an existing Codex terminal, start with the [session client](codex.md). The lower-level bindings below let you keep the transport, prompt history and native permissions in your application. Create one binding for each independently identifiable unit of work. Give an authorized peer the resulting `binding.execution.ref`. A context can be reused by later bindings. An execution reference always points at its original work.

| Host integration | One execution | Observation | Steering | Interrupt |
| --- | --- | --- | --- | --- |
| Codex app-server | One identified turn | Lifecycle, operations and activity markers | With native RPC | With native RPC |
| Claude Agent SDK for Python | One response stream | Lifecycle and forwarded tool operations | Unavailable | Exclusive, single-response client only |

Both bindings default to observation only. Capabilities and peer permissions are separate. Use a narrow [grant](../src/o2i/model.py) when exposing the authority. Do not expose the native RPC channel to the peer. Keep all binding calls on the event loop that owns the authority.

For a streamed run or a graph invocation, see [OpenAI Agents SDK](agents.md) and [LangGraph](langgraph.md). See the [adapter guide](adapter-guide.md) for other runtimes.

## Operation evidence in 0.3

Both bindings advertise `operations`. They correlate native calls using an opaque `operation_id` within one execution. A request can be denied before the tool runs. Neither binding infers `operation.started` from a proposal. A late observer may see only `operation.ended`. Duplicate notifications cannot reopen a finished operation.

| Native signal | O2I event | Meaning |
| --- | --- | --- |
| Codex `item/started` for a mapped item | `operation.requested` | Approval may still be pending. |
| Codex `item/completed` for that item | `operation.ended` | `completed`, `failed`, `declined` and `cancelled` map to `succeeded`, `failed`, `denied` and `cancelled`. Other or missing statuses yield `unknown`. |
| Claude `ToolUseBlock` | `operation.requested` | The model proposed a tool call. |
| Claude `ToolResultBlock` | `operation.ended` | An explicit `is_error=True` maps to `failed`, `False` to `succeeded`. An absent or null flag yields `unknown`. Error text alone cannot establish a denial. |

An operation failure can occur inside a successful execution. Only the matching native turn or response terminal event closes the execution. The bindings omit native IDs, prompts, commands, tool arguments, file contents, results and private reasoning from public events.

## Codex

After the host receives the native turn ID from [Codex app-server](https://learn.chatgpt.com/docs/app-server), bind the turn and forward its notifications. Here `rpc` is the host's existing async function. It accepts a method name and parameters, returns the decoded JSON-RPC result, and raises on errors or timeouts.

```python
from o2i import Authority
from o2i.adapters import CodexTurn

authority = Authority()
agent = authority.agent("Developer")
context = authority.context("Fix a failing test")

binding = CodexTurn(
    authority,
    agent=agent,
    context=context,
    thread_id=thread_id,
    turn_id=turn_id,
    rpc=rpc,
)

# In the host's existing notification loop
binding.notify(method, params)
```

Subscribe to native events before binding and buffer any events that arrive while resolving the turn ID. This prevents a fast completion from going unnoticed. Omit `rpc` for read-only operation.

- **Steering** sends `turn/steer` with the original `expectedTurnId` and a fresh `clientUserMessageId`. A matching result records `acknowledged`. A matching `userMessage.clientId` in an item notification for the same thread and turn records `delivered`. Identical text alone proves nothing. The echo can arrive first.
- **Interrupt** sends `turn/interrupt` with the original thread and turn IDs. Only a matching `turn/completed` with status `interrupted` establishes that the turn stopped by interruption. A natural completion racing the request stays completed.
- **Operations** map `commandExecution`, `fileChange`, `webSearch` and `mcpToolCall` to `execute`, `write`, `search` and `other`. A `dynamicToolCall` maps to `other`. An explicit false success flag indicates failure unless the call was declined or cancelled. Private reasoning items are omitted entirely. Other items produce only `item_started` or `item_completed` activity markers.

The echo check uses fields present in the Codex 0.177.3 app-server schema. With no matching echo, delivery remains unconfirmed. There is no automatic resend or fallback to the next turn.

### Interpreting receipts during a long tool call

An acknowledgement can arrive while the turn is waiting for a tool. In a local Codex 0.177.3 probe, the echo arrived when the tool yielded control. The command was still running. Record dispatch, RPC acknowledgement and the matching input echo separately. If the host can inspect model requests, record first inclusion in a request for the same turn separately as well. None of these observations establishes that the model acted on the input.

An interrupted turn can leave a command running. In the same probe, a command that had already started wrote a temporary marker after the turn reached its interrupted terminal state. Scope the receipt to the turn. A host that needs a stable artifact should independently verify that writers have stopped or use an immutable snapshot. A process exit, an artifact version and an execution terminal state are distinct observations.

To check an integration, run a bounded command in a disposable directory that waits and then writes a marker. Send a steer after the command starts and compare its echo with the tool's return to the model. In a separate run, interrupt the turn after the command starts, wait past the expected write time, and inspect the marker and command exit. Repeat with different tool yield intervals. Keep late tool results associated with their original tool IDs.

## Claude Code

The host already owns a [Claude Agent SDK streaming client](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode). After sending the prompt, bind its response. Forward top-level tool blocks and that stream's [ResultMessage](https://code.claude.com/docs/en/agent-sdk/python). Skipping the blocks leaves only lifecycle evidence.

```python
import claude_agent_sdk as sdk
from o2i import Authority
from o2i.adapters import ClaudeResponse

authority = Authority()
binding = ClaudeResponse(authority)  # read-only
async for message in client.receive_response():
    if isinstance(message, sdk.ResultMessage):
        binding.result(message)
    elif isinstance(message, (sdk.AssistantMessage, sdk.UserMessage)):
        if message.parent_tool_use_id or isinstance(message.content, str):
            continue
        for block in message.content:
            if isinstance(block, (sdk.ToolUseBlock, sdk.ToolResultBlock)):
                binding.block(block)
```

The binding matches the result's `tool_use_id` to the original call. For example, `Bash` maps to `execute`, `Read` to `read` and `Edit` to `write`. An unfamiliar tool or a result without a preceding call uses `other`.

For interruption, use `ClaudeResponse(authority, exclusive_client=client)` only when the host dedicates the streaming client to this single response. The host must prevent queued prompts, automatic follow-ups and reuse of the client for another response. Claude's interrupt targets the client. Without that isolation, a delayed call could stop different work. Use the read-only binding whenever isolation is uncertain.

An SDK acknowledgement alone leaves the execution active. The terminal reasons `aborted_streaming` and `aborted_tools` establish interruption. An error result without explicit abort evidence maps to `failed`, including on older SDKs. A clean success maps to `completed`. The adapter omits steering because queued input can survive the response boundary.

The [streaming probe](../tests/test_claude_live.py) holds the first HTTP response open, writes a second prompt with its own UUID, and only then releases the first response. On the tested versions, both prompts were echoed. The first result listed only the first UUID in `user_message_uuids`. The second prompt triggered another model request and appeared in the next result. This happened with no turn limit on the streaming client.

Checking the active response before writing cannot prevent that rollover. Result UUIDs can help audit consumption after the fact. Keep both steering and nonblocking reply injection disabled on this stream unless a native operation can enforce the target at the point of effect.

On Claude Code 2.1.326 and Python SDK 0.2.205, a tool hook could identify the originating call but could not confine its context to that response. The [hook probe](../tests/test_claude_live.py) matches one local tool call by ID and returns a unique `additionalContext` marker from `PostToolUse` or `PostToolBatch`. With `max_turns=1`, E1 ends before another model request. The test then starts E2 on the same client. Its request contains the first appearance of the marker, inside E1's `tool_result`, with no separate user message echo. Recheck this behavior when upgrading.

## Evidence limits

Neither integration infers `model_visible` from a receipt, an echo or a later tool call. An interrupted outcome confirms the observed terminal state. Other actors such as a native permission callback can also cause that outcome. Keep native approvals in the host unless it explicitly delegates a particular request.

## Reproduce the integration checks

The default test suite uses injected native callbacks. The optional checks below exercise the actual CLI against a local HTTP fixture. Adapter tests connect a second O2I authority over a Unix socket. The Claude boundary probes use the native SDK directly. Model outputs are synthetic. The tests use temporary home directories and require no provider account or API credits.

From a checkout with test dependencies installed, choose a command for an installed CLI. Use a separate test environment for the optional Python SDK.

```sh
O2I_TEST_CODEX=1 python -m pytest -q tests/test_codex_live.py

python -m pip install 'claude-agent-sdk==0.2.205'
O2I_TEST_CLAUDE=1 python -m pytest -q tests/test_claude_live.py
```

Verified with Claude Agent SDK for Python 0.2.205 on two combinations. These checks exercise native targeting and event handling. They do not measure model behavior.

| System | Python | Codex CLI | Claude Code |
| --- | --- | --- | --- |
| macOS | 3.11 | 0.177.3 | 2.1.326 |
| Linux | 3.12 | 0.180.0 | 2.1.304 |

### One reviewer across both harnesses

With both CLIs and the SDK installed, run the two reviewer checks together.

```sh
O2I_TEST_CODEX=1 O2I_TEST_CLAUDE=1 python -m pytest -q \
  tests/test_codex_live.py tests/test_claude_live.py -k reviewer
```

Both tests run the same [Reviewer](../src/o2i/reviewer.py) over a local O2I connection while a native response is still active.

| Fixture | Expected evidence |
| --- | --- |
| [Codex](../tests/test_codex_live.py) executes a command that exits with code 9 | The reviewer observes failure and steers the original turn. The test verifies a matching echo and a single occurrence of the guidance in the next model request on that turn. |
| [Claude](../tests/test_claude_live.py) runs a local MCP tool that returns `is_error=True` | The reviewer observes failure and sends a message to a maintainer's inbox. The host receives it. No intervention is recorded and the message stays out of both model requests. |

The reviewer stays silent on a denial. Test denial and missing-result evidence without starting either CLI using `python -m pytest -q tests/test_adapters.py`.

### Codex delivery checks

The [Codex check](../tests/test_codex_live.py) exercises steering and answers to explicit questions in two configurations.

- `echo-only` leaves the request body unexamined. The receipt closes at `delivered` after a matching native echo and turn completion.
- `request-witness` generates a unique input after the first request starts. The loopback server inspects the next Responses request from the CLI. It requires the original thread and turn in `client_metadata` and exactly one matching user input. Only then does the host call `execution.report(key, "model_visible")`. The following turn includes prior history, which the check excludes using the turn ID.

The unique input is specific to this isolated fixture. In a live deployment, ordinary message text can recur. Leave the receipt at the strongest confirmed stage if you cannot correlate the input with that exact request. Keep raw model requests and native IDs out of public observations.

## When does a tool wait?

Use the native operation and its actual contract. A question mark in a message is not a scheduling instruction.

| Native path | Behavior | Host mapping |
| --- | --- | --- |
| Codex [permission request](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/request_permissions.rs) and [approval RPCs](https://learn.chatgpt.com/docs/app-server) | The requested operation awaits a decision. | Keep the native approval callback. Never authorize by text. |
| Codex [request_user_input](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/request_user_input.rs) | [Plan and Default differ](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/app-server/tests/suite/v2/request_user_input.rs) in `isBlocking`. The handler still awaits its native reply. | Preserve the flag, the original request ID and structured answers. Do not force a global pause or submit a fabricated answer. |
| Codex [request_user_input_async](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/request_user_input_async.rs) or [send_message_to_user_async](https://github.com/openai/codex/blob/rust-v0.177.3/codex-rs/core/src/tools/handlers/send_message_to_user_async.rs) | The tool emits an asynchronous message and returns immediately. Check the advertised tool set. A stock host configuration may expose only the message tool. | For a matching explicit message call `binding.invite(text, recipient=grant.subject)` once. The reply uses the original turn ID. Never issue an invitation for commentary or a tool log. |
| Claude Agent SDK [permissions and AskUserQuestion](https://code.claude.com/docs/en/agent-sdk/user-input) | A tool requiring a callback waits for its result. | Keep the native policy and callback. The streaming adapter cannot safely inject a response scoped to a single turn. |

O2I leaves admission policy to the host. A native thread may contain many operations. A waiting tool does not imply that every independent operation on that thread has stopped.
