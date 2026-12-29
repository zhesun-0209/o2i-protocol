# Who receives a message, and which execution may it change?

[O2I 0.3](../spec/README.md) separates observation, agent mail and execution control. The [Python guide](python.md) shows how to use them. The [reviewer](reviewer.md) applies the same decision logic across harnesses.

## Three decisions

| Question | Target | Who decides? |
| --- | --- | --- |
| What happened? | Execution | The host publishes authorized facts. An observer chooses what to read or follow. |
| Who receives a message? | Agent | The sender names the recipient. The receiving host accepts or rejects delivery. |
| Which work may change? | One exact execution | The caller targets a direct intervention. Only the recipient can select work for an incoming ordinary message. The execution owner enforces both paths. |

The same rules apply in both directions, with independent grants. A context groups executions for discovery and observation. Several agents may share it, and one agent may work across contexts. No shared memory, default execution or permission follows from membership. Anonymous executions remain independently observable and addressable under their grants.

```mermaid
flowchart LR
    S[Peer] -->|Message to R| I[Private inbox of R]
    I -->|Explicit read| R[Recipient]
    I -->|Recipient policy selects E1| G[Check permission and exact target]
    S -->|Direct intervention on E1| G
    G -->|Apply only to E1| E1
    subgraph C[Same agent and context]
        E1[Execution 1]
        E2[Execution 2]
    end
    E1 -.->|Authorized events| S
    E2 -.->|Authorized events| S
```

## Delivery belongs to the recipient

The receiving authority opts an agent into messaging. The Python SDK keeps a private, in-memory inbox for each enabled agent and context pair. Only the host decides when to read, notify or wake a model. The inbox needs no resource ID.

- **Recipient.** Address the full agent reference. Isolate tenants. Authenticate the sender independently of any claimed identity.
- **Scope.** A context selects an exact inbox partition. Unscoped mail requires separate permission and can only be forwarded to an execution with no context.
- **Content.** Mentioning work in a message grants no access, triggers no fetch and selects no execution.

An inbox acknowledgement confirms host acceptance only. It grants no reply rights and reveals no private execution IDs. The recipient can read permitted mail on demand.

## Input belongs to one execution

| Situation | Receiver behavior |
| --- | --- |
| Zero, one or several candidates | Keep the message available. Never select by recency, idleness or candidate count. |
| Recipient selects E1 explicitly | Check the agent, context and sender's original and current [steering grants](../spec/README.md#5-intervention). The adapter must enforce E1 at the point of effect. Inbox access or a subscription alone cannot authorize injection. |
| An answer to an outstanding request | Validate the original execution and request ID through [`requests.respond`](../spec/README.md#61-requests-and-responses). A message referencing a question carries no such permission. |
| E1 ends before dispatch | Expire the action. Never start or select E2 as a fallback. |
| Outcome is ambiguous | Inspect the receipt or repeat the identical O2I submission with its original ID. Never repeat the native write directly. |

The SDK records message acceptance separately from intervention. The first authorized forward binds the authenticated sender, recipient and message ID to one execution and intervention ID before dispatch. Reusing a message ID across different contexts for that recipient conflicts. This binding prevents two consumers from steering different executions with the same message. Stop retries if the binding is lost.

## What an observer can rely on

Start with the execution status and cursor, then follow changes. Request earlier events while retained. Report gaps explicitly. A cursor orders published facts within one execution and authorized view. It cannot establish causality or guarantee that earlier advice still applies.

The host declares the optional `operations` and `progress` observation families per execution. An operation is an activity inside that execution. Its opaque ID correlates events. Steering still targets the execution.

| Event | Evidence required |
| --- | --- |
| `operation.requested` | A call or action was proposed. |
| `operation.started` | The runtime confirmed execution began. |
| `operation.ended` | The operation ended. Its outcome is `succeeded`, `failed`, `denied`, `cancelled` or `unknown`. |
| `progress.updated` | The agent publicly reported a plan, progress or conclusion. The claim remains unverified. |

Publish only witnessed stages. A denied operation can end without starting. A late observer may see only a result. Distinguish concurrent attempts when the runtime can identify them. Keep hidden retries within the logical call. Use the standard categories `read`, `search`, `write`, `execute`, `interact`, `delegate` or `other`. Adapters can publish domain-specific information in separate custom events.

Event readers share one published stream per execution. Requests, mail and artifacts have independent access checks. Read them separately and review the [deployment boundaries](../SECURITY.md).

## Test the boundary before expanding the protocol

**Routing.** Give reviewer R two executions in context C, another in D, and a teammate in C. Mail restricted to R in C reaches neither D nor the teammate. With explicit authority to forward to E1, two racing consumers produce at most one dispatch. If E1 ends first, E2 receives nothing. Swap roles and repeat with independent grants.

**Interoperability.** Run one reviewer against two runtimes. It should distinguish a failed operation from a denied one, inspect permitted evidence and decide whether intervention is still useful. Test read-only access and a lost reply. Keep harness names out of the review logic.

**Maintenance.** Recheck the closest existing mechanism before adding a feature. Keep mappings in adapters, convenience behavior in the SDK and review policy in applications. Require a reproducible interoperability gap and a migration plan before changing shared semantics.

| Upstream comparison | Assumption to recheck |
| --- | --- |
| [A2A references](https://a2a-protocol.org/latest/specification/) and [Claude team mailboxes](https://code.claude.com/docs/en/agent-teams#architecture) | Grouping, recipient identity and execution selection can differ. |
| [ACP prompts](https://agentclientprotocol.com/protocol/v2/prompt-lifecycle#prompts-during-active-work) and [AHP steering](https://microsoft.github.io/agent-host-protocol/specification/chat-channel#steering-messages) | A pending prompt may survive a turn change. An O2I intervention expires with its execution. |
| [AG-UI calls](https://docs.ag-ui.com/spec/1.0/events/tool-calls) and [computer actions](https://developers.openai.com/api/docs/guides/tools-computer-use) | Generating an action cannot prove that it ran. |
| [Adapter checks](compatibility.md#review-an-adapter-change) and [run input queues](https://openai.github.io/openai-agents-python/running_agents/) | Verify native targeting, unread input and receipt evidence on each supported version. |
