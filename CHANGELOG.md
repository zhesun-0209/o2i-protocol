# Changelog

## 0.3.2

The Python SDK adds a [local Codex session client](docs/codex.md). The wire stays at `0.3`.

- Discover loaded Codex threads and attach a standalone server with read-only defaults. Host several independent bindings in one process or supply your own native event reader.
- Follow an authorized context across turns with an independent reviewer. Pin every intervention to a single turn. Recover the event cursor after a peer disconnect without duplicating the action.
- Settle pending receipts and revoke controls when the native connection ends. Keep the original terminal running on detach. The optional `codex` extra supplies the Unix WebSocket transport.

## 0.3.1

SDK update for wire `0.3`. Both peers can keep their existing 0.3 frames, scopes and receipt handling.

- [Opt-in model reviewer](docs/reviewer.md#use-a-model-for-the-decision) with separately authorized evidence. Codex dynamic tools now emit operations. Private reasoning markers no longer invalidate pending reviews. A terminal execution releases its dispatch handler.
- [OpenAI Agents](docs/agents.md) and [LangGraph](docs/langgraph.md) bindings with optional SDK dependencies. Read the [verification limits](docs/compatibility.md#tested-runtimes) for each host.
- [Adapter checker](docs/conformance.md) for disposable fixtures or read-only inspection of existing work. CI runs pinned SDK checks and reports upstream releases weekly.
- [Developer site](website/README.md), [first adapter guide](docs/adapter-guide.md) and [live reviewer field notes](docs/field-notes.md). The 0.2 journal is archived under `0.2/`.

## 0.3.0

Wire version `0.3` requires a coordinated upgrade. Both peers check the exact version during discovery and initialization. A 0.2 application should stay on its matching SDK until both ends are ready.

- [Observation](spec/README.md#42-observation-families) adds optional operation stages, public progress and a cursor-consistent snapshot. Declare observation families before publication. Move custom events out of the reserved `operation.` and `progress.` prefixes.
- [Agent mail](spec/README.md#62-agent-messages) adds one method, `messages.send`. The default host receives nothing until an inbox is opened and the sender is granted access. Reading and forwarding remain local.
- [Questions and approvals](spec/README.md#61-requests-and-responses) support bounded waits and pagination. Existing answers remain tied to their original execution.
- [Reviewer](docs/reviewer.md) adds a reference policy and local CLI. Codex and Claude adapters expose correlated operations without forwarding command contents. Only a verified native target supports steering.
- The [0.2 journal](website/README.md) remains a reproducible historical snapshot.

## 0.2.0

Execution-bound nonblocking input, one authorized response and separate delivery evidence. See the [0.2 specification](https://github.com/zhesun-0209/o2i-protocol/blob/v0.2.0/spec/README.md).
