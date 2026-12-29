# O2I · Observation-to-Intervention Protocol

**Observe work already in progress. Intervene only when needed, on the execution you observed.**

[Specification 0.3](spec/README.md) · [Python SDK](docs/python.md) · [Codex & Claude Code](docs/adapters.md) · [JSON Schema](spec/schema.json) · [中文](docs/zh-CN.md)

[Cross-harness reviewer](docs/reviewer.md) · [Build an adapter](docs/adapter-guide.md) · [Check compatibility](docs/conformance.md) · [Developer site](website/README.md) · [Migration from 0.2](spec/README.md#63-upgrade-from-02)

One agent can check another's progress many times without sending any input. The host grants observation and intervention separately. A reviewer can read progress, a second peer can also steer, and neither needs permission to stop the work.

What happens if the agent finishes while a reviewer is deciding whether to intervene? O2I gives each execution a stable address. If a new instruction for **E1** arrives after **E2** has started, the host rejects it as stale. E2 keeps running. The reviewer can continue observing and make a fresh decision.

```mermaid
sequenceDiagram
    participant P as Observer
    participant H as Host adapter
    participant A as Agent
    A->>H: E1 already running
    P->>H: Follow context
    H-->>P: E1 and its visible events
    P->>H: Steer E1
    H-->>P: Accepted
    H->>A: Input bound to E1
    A-->>H: Matching input echo
    H-->>P: Delivered
    A->>H: E1 completed, E2 started
    P->>H: Interrupt E1
    H-->>P: Stale · E2 continues
```

## One reviewer, different runtimes

**Should a failed validation trigger a correction?** A report may need repair, or the task may be testing that an invalid report is rejected. In a [live review experiment](docs/field-notes.md), a single policy distinguished these cases across two different CLIs. Only the host with an exact turn handle could insert guidance.

The [reference reviewer](docs/reviewer.md) reads the same operation events on Codex and Claude Code. A failed operation can trigger one correction on an authorized execution. If the runtime cannot safely steer, the reviewer can instead notify a designated agent. A denied operation stays visible without generating a workaround. The CLI defaults to observation only.

An inbox accepts mail for an agent, optionally restricted to one context. Receiving a message never starts work, grants a reply or silently injects text into a running turn. The recipient controls forwarding. See [agent messages](spec/README.md#62-agent-messages).

## Reply while work continues

An agent can ask a question and keep working. A host calls `execution.invite(...)` to offer **one reply from one authorized participant on that execution**. A responder needs `respond.input` and no general steering privilege. A late reply expires. Native tools that require a decision still wait.

[Try the SDK example](docs/python.md#nonblocking-replies) · [Native waiting behavior](docs/adapters.md#when-does-a-tool-wait) · [0.1 specification](https://github.com/zhesun-0209/o2i-protocol/tree/v0.1.0)

## Try it in a minute

Use Python 3.11+ on Linux or macOS. The SDK has no third-party runtime dependencies. The demo runs two real processes with deterministic handlers, a private Unix socket and no model calls.

```sh
git clone https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo
o2i check --adapter reference
```

The writer starts first. A reviewer joins, asks it to switch to Celsius and reads the updated artifact. The writer can also call the reviewer over the same connection. Look for these lines in the output.

```text
Steer     accepted → acknowledged → delivered
Artifact  Temperature: 20°C
Late E1   stale · E2 still active
Stop E2   accepted → interrupted
```

Try a second implementation with the [standalone Node.js peer](examples/peer.mjs) and [Python publisher](examples/publisher.py). See [how to run them](docs/python.md#two-languages).

## What travels over the wire?

| Concept | Contract |
| --- | --- |
| **Authority** | Owns a namespace and resolves references. One adapter can run independently, or one host can manage several adapters. |
| **Agent** | Optional identity of the participant performing the work. |
| **Context** | Groups executions and lets a peer follow new ones through idle periods. Each harness keeps its own memory. |
| **Execution** | One addressable unit of work. It may contain many tool calls and model requests. |
| **Observation** | Read authorized status, cursor-based events or explicitly published artifacts. |
| **Message** | Deliver a note to a recipient, independently of any active execution. |
| **Intervention** | Submit a targeted `steer` or `interrupt` and check its evidence. A retry with the same identity cannot silently start new work. |

An accepted request tells you the host admitted it. A matched echo establishes delivery. Only direct evidence of inclusion in a model request warrants `model_visible`. None of these signals measures whether the model followed the advice.

## Connect an existing harness

```python
from o2i import Authority
from o2i.adapters import CodexTurn

owner = Authority()
# Use IDs and the RPC function from the host's existing app-server connection.
turn = CodexTurn(owner, thread_id=thread_id, turn_id=turn_id, rpc=rpc)
target = turn.execution.ref
# Forward native notifications as they arrive.
turn.notify(method, params)
```

| Reference binding | Observe | Steer | Interrupt |
| --- | --- | --- | --- |
| Codex app-server | Lifecycle, operations and redacted activity | Exact turn | Exact turn |
| Claude Agent SDK | Lifecycle and forwarded tool operations | Unsupported | Exclusive single-response client only |
| [OpenAI Agents SDK](docs/agents.md) | Streamed run and correlated tool items | Run-local queue | Run cancellation |
| [LangGraph](docs/langgraph.md) | Invocation and parallel node tasks | Unsupported | Agent Server only, by thread and run ID |
| Custom harness | Host-selected events | Opt in | Opt in |

[Binding instructions and native CLI tests](docs/adapters.md) · [Adapter design and compatibility](docs/compatibility.md) · [Grant and connect](docs/python.md)

The [SDK release](https://github.com/zhesun-0209/o2i-protocol/releases/tag/v0.3.1) includes a wheel, a source package and an offline website. For optional integrations install only what you need from a checkout, e.g. `python -m pip install '.[agents]'`, `'.[langgraph]'` or `'.[review]'`. Read the [architecture decisions](docs/architecture.md) and [SDK roadmap](docs/ecosystem.md) before proposing a new runtime or language.

## Discovery and trust

Each independently started peer needs a point of contact. On one machine, `o2i discover` lists candidates in a [private runtime directory](docs/discovery.md). Across machines, configure a [trusted TLS endpoint](docs/tls.md) and expected authority ID. Credentials travel separately from discovery. Authenticate once per link and grant each direction independently. No central coordinator is required.

## Implement O2I in another language

1. Read the [core semantics](spec/README.md) and [duplex framing](docs/transport.md).
2. Validate frames against [JSON Schema 2020-12](spec/schema.json) and the [positive and negative vectors](spec/vectors.json).
3. Exercise terminal races, permission boundaries, reconnects and evidence with the [test suite](tests/).

```sh
python -m pip install -e '.[test]'
python -m pytest -q
```

**Scope of 0.3.** Upgrade both peers together. The reference host keeps state in memory. Reconnects to a running authority preserve receipts. A fresh process uses a fresh namespace. Starting work, durable recovery, memory synchronization, orchestration and evaluation remain with the application. Review the [deployment limits](SECURITY.md) before connecting external peers.

[MIT license](LICENSE) · [Contributing](CONTRIBUTING.md)
