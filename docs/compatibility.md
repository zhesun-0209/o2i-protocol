# Adapter design and compatibility

An observer may join halfway through a run, check progress repeatedly and stay silent. The observer decides when to act. The host decides which actions the observer may take. O2I gives both parties a stable reference for the work in question.

## Tested runtimes

The SDK package and wire versions evolve separately. For SDK 0.3.2 and wire 0.3 the following table records the strongest check performed on each binding.

| Binding and baseline | Execution boundary | Verification and limit |
| --- | --- | --- |
| [Local Codex attachment](codex.md), CLI 0.177.3 on macOS and 0.180.0 on Linux | One loaded thread per binding and one execution per turn | Late subscription, native same-turn input, scoped mail, a stale target, interruption and a later turn after detach. The local socket requires an accessible app-server. |
| Codex CLI 0.180.0 | One thread ID and turn ID pair | [Live model](field-notes.md) and deterministic CLI probes. A trusted trace verified the text in a later input to the same turn. The RPC response alone cannot establish this. |
| Claude Code 2.1.304 and Python SDK 0.2.205 | One response stream | Live model and deterministic CLI probes. A scoped note entered the inbox. No steering. An exclusive client can request interruption. |
| [OpenAI Agents](agents.md) 0.30.0 with openai 3.76.1 | One streamed run | Real SDK and scripted model. Input is confined to one queue. The queue itself only confirms admission. |
| [LangGraph](langgraph.md) 1.3.6 and langgraph-sdk 0.4.17 | One graph invocation or server run | Real local graph with parallel tasks and checkpoint resume. Server cancellation tested through the real SDK with simulated HTTP responses. No hosted service tested. |

The [CI workflow](../.github/workflows/ci.yml) runs the core suite on Python 3.11–3.13 and the pinned SDK tests on 3.12. Manual and weekly runs also check pinned native CLIs with local fixtures and report registry versions. Registry availability alone never upgrades these pins. For a new target, start with the [adapter guide](adapter-guide.md) and [conformance kit](conformance.md).

## When to use O2I

If you own one Codex client and need to steer its current turn, the [native API](https://learn.chatgpt.com/docs/app-server) already supports `expectedTurnId`. O2I is useful when independently running peers need the same guarantees across different harnesses.

[A2A](https://a2a-protocol.org/latest/specification/) gives a caller a task ID and a lifecycle for delegated work. A single delegated task can span several attempts. A host may expose each attempt as a separate O2I execution while keeping the A2A task open. It may also expose a single execution if the runtime can enforce that boundary. A task ID by itself does not identify the attempt the observer saw.

Consider advice based on execution E1. E1 ends before the advice arrives. Should a future execution receive it?

| Interface | What the sender can rely on |
| --- | --- |
| [ACP v2 Preview, session/prompt](https://agentclientprotocol.com/protocol/v2/prompt-lifecycle#prompts-during-active-work) | The agent can accept input during active work. It decides whether the message steers that work or starts new work. |
| [AHP, steering messages](https://microsoft.github.io/agent-host-protocol/specification/chat-channel#steering-messages) | The host can retain pending input on the chat while idle and consume it when a turn becomes active. |
| [O2I 0.3, targeted steering](../spec/README.md#5-intervention) | A new steer for E1 expires with E1. The adapter cannot silently apply it to E2. |

These behaviors answer different needs. Chat clients often want a message to survive a turn change. An observer may instead need advice to expire. AHP also supports [turn-specific cancellation](https://microsoft.github.io/agent-host-protocol/reference/chat.html#chat-turncancelled). The comparison above concerns text input. A host can use either protocol alongside O2I if it can enforce the requested boundary.

## Map one unit of work

Capture the execution reference when reading events. Carry that reference through the decision and dispatch. Resolving “current turn” after the observer finishes thinking could select a successor.

| O2I concept | [Codex app-server binding](../src/o2i/adapters/codex.py) | [Claude Agent SDK binding](../src/o2i/adapters/claude.py) |
| --- | --- | --- |
| Execution | Bind one `threadId` and `turnId` pair. | Bind one response stream. |
| Observation | Filter by both IDs. Map selected item statuses to operation outcomes, including explicit denial. | Match top-level tool requests and results within one stream. Missing error flags yield an unknown outcome. |
| Steer | Set `expectedTurnId` to the bound turn. Correlate `clientUserMessageId` with `userMessage.clientId` on that turn. | Omit steering. Queued input can reach a later response. |
| Interrupt | Send the original IDs to `turn/interrupt`. Check the matching `turn/completed` status. | Only an exclusive single-response client can expose [interrupt](https://code.claude.com/docs/en/agent-sdk/python). Check the response's terminal reason. |

The host keeps native handles private. It issues an O2I reference with `authority`, `kind` and `id`. A context groups executions for discovery. Group membership alone grants no access to execution history or controls.

Start with observation only. For each additional operation, identify the native check or exclusive handle that confines its effect to the target. If neither exists, omit that operation. Field translation alone cannot prevent an input queue from crossing execution boundaries.

Check the three lists in [`execution.get`](../spec/README.md#41-paging-and-subscriptions). `observations` advertises event families such as [operations](adapters.md#operation-evidence-in-03). `modes` advertises native controls. `allowed` narrows those controls to the caller's permissions and current execution state. An observer can see failures even when `allowed` is empty. A separately authorized inbox can accept a notification without changing the execution.

## Keep local controls local

A host can freeze a dedicated sandbox without ending the execution. O2I 0.3 leaves process pause, resume and workspace capture to the host. The host must still check the original execution at dispatch. Capturing files supplies no evidence that a remote model stopped or that a later correction reached it. Do not represent a reversible pause as a terminal interrupt.

## Review an adapter change

Include a mapping like the table above in the pull request. For each advertised operation, supply a deterministic test using an injected native callback. Check these cases as applicable.

| Check | Expected result |
| --- | --- |
| Two observers read the same execution | Both see the permitted events. Only a peer with the appropriate grant can act. Reading events never invokes a control callback. |
| Parallel tools finish in reverse order, followed by a replay | Each outcome retains its original opaque ID. No duplicate operation or raw tool data appears. |
| A proposal is denied or a result lacks a status | Do not invent execution start, infer success from completion or treat a denial as a reason to retry. |
| The [same reviewer](adapters.md#one-reviewer-across-both-harnesses) observes two live failures | Check the precise native input on a steerable target and inbox isolation on a target without steering. |
| A peer can answer a question but lacks steering permission | A valid request accepts only one answer. An unsolicited steer is denied. Native approval still requires a separate decision. |
| E1 ends before dispatch and E2 starts | Pending operations for E1 expire. E2 receives nothing. |
| A peer retries an identical intervention after losing a reply | The same principal, target and intervention ID return the original receipt without a second native call. |
| The runtime acknowledges input without an echo | Record acknowledgement. Only correlated delivery evidence warrants `delivered`. Only a trusted model request containing that input warrants `model_visible`. |
| An interrupt races normal completion | Preserve the observed terminal state. An acknowledgement alone cannot establish interruption or process exit. |

Use the [adapter checks](../tests/test_adapters.py) and [reply checks](../tests/test_replies.py) as examples. Run the [repository checks](../CONTRIBUTING.md) and the relevant [native probes](adapters.md#reproduce-the-integration-checks). Record runtime and SDK versions, exposed modes and observed evidence. If an upgrade weakens a guarantee, disable the affected mode or retain the last verified version until a regression test demonstrates a safe binding.

## Keep releases compatible

The [wire version](../spec/README.md#31-initialization) is checked for exact equality during `hello`. Track package versions and upstream CLI versions separately. Keep native field changes in the adapter when observable behavior is unchanged. For incompatible changes to fields, permissions or receipt meanings, propose a new wire version with migration examples and update the spec, schema, vectors and tests together. Never rely on peers ignoring unexpected fields.
