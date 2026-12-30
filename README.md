# O2I · Observation-to-Intervention Protocol

[![Conformance](https://github.com/zhesun-0209/o2i-protocol/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/zhesun-0209/o2i-protocol/actions/workflows/ci.yml)
[![GitHub release](https://img.shields.io/github/v/release/zhesun-0209/o2i-protocol?label=SDK)](https://github.com/zhesun-0209/o2i-protocol/releases/latest)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**O2I lets one agent observe another agent’s work and intervene in exactly the execution it reviewed.** The agents can use different runtimes. Each host decides who may read progress, send a message or change a running execution.

[Attach to Codex](docs/codex.md) · [Quickstart](#quickstart) · [Specification 0.3](spec/README.md) · [Python SDK](docs/python.md) · [Adapter guide](docs/adapter-guide.md) · [Field notes](docs/field-notes.md) · [中文](docs/zh-CN.md)

## Join a running Codex session

Leave the original terminal open. In this checkout, install the optional client with `python -m pip install '.[codex]'`. Use `o2i sessions` to find a loaded thread on the local Codex daemon. [Provision a private token](docs/codex.md#start-with-observation) for the host and reviewer, then run them in separate shells.

```sh
# Host
o2i attach codex --thread "$THREAD"

# Reviewer, using the authority and context printed by the host
o2i review "$AUTHORITY" --follow "$CONTEXT"
```

Both commands default to observation. The reviewer can stay through later turns. To allow targeted guidance, enable `--allow-steer` on the host and `--steer` on the reviewer. Add `--current-turn` to the host to exclude successors. Ctrl-C detaches the host while the original terminal keeps working. [Session guide and failure handling](docs/codex.md)

## Why target an execution?

A reviewer notices a failed check during **E1**. While it inspects the evidence, the agent finishes E1 and starts **E2**. Where should the correction go?

A steer addressed to E1 expires with E1. The host rejects the late request as `stale`. **E2 receives nothing.** The reviewer can follow the next execution, take another look or remain silent. Reading progress never requires permission to steer.

```mermaid
sequenceDiagram
    participant R as Reviewer
    participant H as Agent host
    participant A as Working agent
    A->>H: E1 starts
    R->>H: Read E1 progress
    H-->>R: A check failed
    alt E1 is active and steering is authorized
        R->>H: Steer E1
        H->>A: Submit to the E1 handle
        H-->>R: Report available delivery evidence
    else E1 ends during review
        A->>H: E1 completes, E2 starts
        R->>H: Steer E1
        H-->>R: Stale
        Note over A: E2 continues unchanged
    end
```

## Quickstart

On Linux or macOS with Python 3.11+, run a writer and a reviewer locally. The demo uses two processes, a private Unix socket and deterministic handlers. It needs no model credentials.

```sh
git clone --depth 1 https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo
o2i check --adapter reference
```

The reviewer asks the writer to switch from Fahrenheit to Celsius. Look for the revised artifact and the rejected late request.

```text
Steer     accepted → acknowledged → delivered
Artifact  Temperature: 20°C
Late E1   stale · E2 still active
Stop E2   accepted → interrupted
```

The [conformance checker](docs/conformance.md) exercises a binding with fixtures. Verify native effects separately on the runtime you deploy. For a second language, run the [Node.js peer and Python publisher](docs/python.md#two-languages).

## Choose the right operation

| What the peer needs | Address | What the host guarantees |
| --- | --- | --- |
| Observe progress | Execution | Read authorized status, ordered events or published artifacts without adding input. |
| Send a note | Agent, optionally within a context | Inbox acceptance leaves forwarding to the recipient. Receiving mail starts no work. |
| Answer a question | Open request on one execution | One authorized reply can arrive while work continues. Native approvals keep their own blocking rules. |
| Steer or interrupt | Exact execution | Check the target and grant. Refuse unsupported control and reject stale targets. |

An **authority** owns the namespace. A **context** groups executions for discovery and continuous observation, including across idle periods. An execution can contain many model requests and tool calls. Each runtime owns its memory. [Addressing and lifecycle](spec/README.md) · [Message routing](docs/architecture.md) · [Nonblocking replies](docs/python.md#nonblocking-replies)

A receipt tells you how far the input got. Host acceptance, a native acknowledgment and a matching input echo provide different evidence. Claim `model_visible` only when there is direct evidence of inclusion in a model request. Determining whether the agent acted on a suggestion requires a further check.

## One reviewer across runtimes

A validator rejects a report. A reviewer should intervene if the goal is to publish a correct report. If the goal is to test the validator, rejection may be the expected result.

In [20 live runs on synthetic tasks](docs/field-notes.md), the same reviewer policy handled both cases. Each of the four Codex corrections appeared exactly once in a subsequent model request on the intended turn. The four Claude Code corrections went to a designated inbox. In all eight expected-rejection cases the reviewer stayed silent. Four valid-report runs skipped the model review. These checks establish routing behavior under the tested conditions. They do not measure improvement in task quality.

| Reference binding | Observable unit | Steering | Interruption |
| --- | --- | --- | --- |
| [Codex app-server](docs/adapters.md) | Turn | Exact turn | Exact turn |
| [Claude Agent SDK](docs/adapters.md) | Response | Unsupported | Exclusive single-response client only |
| [OpenAI Agents SDK](docs/agents.md) | Streamed run | Run-local queue acknowledgment | Run cancellation |
| [LangGraph](docs/langgraph.md) | Invocation and node tasks | Unsupported | Agent Server by thread and run ID¹ |

¹ The Agent Server cancellation binding has fixture coverage. Check [tested versions and limits](docs/compatibility.md) before enabling a control.

The [reviewer CLI](docs/reviewer.md) starts in observation-only mode. An adapter should expose only the actions its native handles can confine to the selected execution. Start with observation and add a control once you can show that a delayed request for E1 never changes E2.

## How O2I fits

[A2A](https://a2a-protocol.org/latest/specification/) covers delegation and task progress. [ACP](https://agentclientprotocol.com/protocol/v2/prompt-lifecycle#prompts-during-active-work) lets a client submit prompts during active work. [AHP](https://microsoft.github.io/agent-host-protocol/specification/chat-channel#steering-messages) synchronizes chat state and pending steering across clients. O2I adds an independent contract for peers that need to follow live work with separate read and control grants and a strict intervention lifetime. The same application can use several of these protocols. [Design rationale](docs/architecture.md)

## Build with O2I

| Goal | Start here |
| --- | --- |
| Connect two processes | [Local discovery](docs/discovery.md) · [Trusted TLS endpoint](docs/tls.md) · [Security](SECURITY.md) |
| Integrate a harness | [Adapter walkthrough](docs/adapter-guide.md) · [Compatibility checks](docs/compatibility.md) · [Reference bindings](src/o2i/adapters) |
| Implement a peer | [Duplex transport](docs/transport.md) · [JSON Schema](spec/schema.json) · [Test vectors](spec/vectors.json) |
| Upgrade or contribute | [Migration from 0.2](spec/README.md#63-upgrade-from-02) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [SDK roadmap](docs/ecosystem.md) |

**Wire 0.3 and Python SDK 0.3.2.** The attachment client works with existing wire 0.3 peers. The reference authority keeps state in memory. No central coordinator is required. Applications own task creation, durable recovery, evaluation and orchestration. [Release artifacts](https://github.com/zhesun-0209/o2i-protocol/releases) · [Offline developer site](website/README.md) · [MIT license](LICENSE)
