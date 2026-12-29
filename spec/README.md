# Observation-to-Intervention Protocol · 0.3

**Wire version `0.3` · Execution observations, agent messages and targeted interventions**

An O2I participant can join work that another participant started, observe its progress and request a change to **that exact execution**. The host keeps control of execution, credentials and memory. Peers can play both roles on the same connection.

[Frame schema](schema.json) · [Test vectors](vectors.json) · [Stream binding](../docs/transport.md) · [Local discovery](../docs/discovery.md) · [TLS](../docs/tls.md)

The keywords MUST, MUST NOT, SHOULD and MAY have their [BCP 14 meaning](https://www.rfc-editor.org/rfc/rfc8174). This document defines semantics. The schema defines parsed frame shapes. A conforming implementation enforces both, including checks that a schema cannot express.

## 1. Identity

| Concept | Meaning |
| --- | --- |
| Authority | Logical owner of a namespace. It assigns references, resolves them, enforces access and reports authoritative state. |
| Agent | Optional identity of a worker. It can receive messages and work across contexts. |
| Context | Optional group with an append-only stream of execution references. It supports discovery and continuous observation across idle periods. |
| Execution | An independently addressable instance of agent work with a stable identity and bounded lifecycle. |
| Participant | A caller or host. Authorization applies to an authenticated principal, independently of which agent performs the work. |

A resource reference has exactly three case-sensitive components.

```json
{"authority":"7807ca43-432c-4d38-a01b-df9b63f987e7","kind":"execution","id":"e7"}
```

- `authority` is a canonical lowercase, hyphenated UUID. A host SHOULD generate a random UUID per independent namespace. It MAY retain one across restarts only if it restores resource bindings and retry history without ambiguity.
- `kind` is `agent`, `context` or `execution`. Resource IDs match `[A-Za-z0-9_-][A-Za-z0-9_.~-]{0,127}` in full. IDs are opaque. Authorities MUST NOT recycle a triple, including after eviction or termination.
- An endpoint is a route to an authority. Changing the route does not change resource identity. A host MUST NOT silently resolve another authority's references against local IDs.
- Each execution has zero or one agent and zero or one context. Both associations are fixed for that execution. Contexts can include parallel executions and different agents. Context membership conveys no memory, prompt access, or authority to act. Cross-authority membership writes are outside 0.3.
- An adapter may manage one harness or many. No central directory is required. Agent identity, native session ID, process ID and network address are independent.

## 2. Lifecycle

```mermaid
stateDiagram-v2
    [*] --> active
    active --> completed: normal end
    active --> interrupted: confirmed external stop
    active --> failed: execution error
```

An execution appears when the owner can identify the work and its boundary. Joining halfway through is valid. The owner MUST NOT invent earlier events. Waiting for a tool, approval or input leaves the state `active`. An execution may expose zero intervention modes.

Terminal states are immutable. Normal completion says nothing about task quality. An interruption promises neither rollback nor termination of unrelated processes. Silence, disconnection and a caller timeout establish no terminal state. A client that cannot confirm status treats its knowledge as unknown.

A host MUST emit `execution.started` as sequence 1 when exposing work. Each known terminal transition produces exactly one final `execution.ended` carrying `{"state":"completed"}` or the corresponding terminal value. No further execution events follow. A continuing conversation creates a new execution. O2I does not specify how to start, pause, resume or schedule work.

## 3. Discovery and connection

Two independent peers need at least one shared point of contact. They MAY use [a local private directory](../docs/discovery.md) or an explicitly provisioned [TLS endpoint](../docs/tls.md). Alternative discovery providers can supply the same expected authority and transport configuration. A UUID does not encode a route. A candidate, PID or display label MUST NOT grant access.

The reference binding uses [duplex JSON-RPC over a byte stream](../docs/transport.md). Both sides MUST process incoming requests while their outbound calls are pending. Every O2I method requires an RPC ID. One incoming connection is sufficient for both directions. No callback URL is required.

### 3.1 Initialization

The connector MUST establish a trusted transport before transmitting a credential. One `hello` request initializes both directions.

| Parameter | Value |
| --- | --- |
| `version` | `"0.3"` |
| `authority` | Connector's claimed routing ID |
| `target` | Expected listener authority ID |
| `token` | A per-caller bearer credential, 32–128 characters from the URL-safe Base64 alphabet without padding |

Version matching is exact. A listener MUST reject a version mismatch with `-32000`. Peers MUST NOT automatically downgrade.

The listener verifies the version, target and credential and replies with `{"version":"0.3","authority":"<listener UUID>"}`. The connector MUST check both fields before issuing operations or serving reverse calls. On failure, discard the connection. Do not send the credential to another candidate. Repeating `hello` on the same connection is invalid.

Use a fresh high-entropy token, e.g. 32 random bytes encoded as unpadded Base64url. Keep it out of references, descriptors, output and logs. The listener resolves the credential to a locally trusted principal and grants. The connector independently authorizes reverse calls for the verified listener. Reverse access defaults to none. The connector's claimed routing ID MUST NOT select privileges. If the host needs a verified connector ID, bind it to the principal out of band.

### 3.2 Permissions

The serving side checks the principal, action and **exact target** on each request. Resource inclusion in a context does not imply access to the execution. Reading execution events does not authorize input, intervention or approval. A caller can receive only an intervention right and a target reference. It can still inspect its own receipts.

| Method | Required action | Response |
| --- | --- | --- |
| `resources.list` | `discover` | Page of visible resource records |
| `context.follow` | `context.follow` | Page of execution references |
| `execution.get` | `observe.status` | Snapshot |
| `events.read` | `observe.events` | Page of execution events |
| `intervention.submit` | `intervene.steer` or `intervene.interrupt` | Receipt |
| `intervention.get` | Original action and submitting principal | Current receipt |
| `artifacts.list`, `artifacts.read` | `observe.artifacts` | Page of IDs or text |
| `messages.send` | `message.send` on the recipient and specified context. Omitting context additionally requires `message.send_unscoped` | Inbox acceptance |
| `requests.list`, `requests.respond` | `respond.input` or `respond.approval` | Visible requests or resolution with an optional response receipt |
| `requests.receipt` | `respond.input` and original responding principal | Evidence for a nonblocking reply |

Scopes are independent. A missing or hidden target and an unauthorized request share the same denial. Implementations SHOULD filter private material before publication, limit retained data and avoid disclosing ungranted relationships. The reference SDK fixes grants per connection. Close affected connections to revoke existing sessions.

## 4. Observation

Except for `hello` and `resources.list`, every method takes `target`, a full object reference. `context.follow` targets a context. `messages.send` targets an agent. All other targeted calls address an execution. Never infer a target from a mutable "current" or "latest" alias.

### 4.1 Paging and subscriptions

Catalog, context, event and artifact pages have `items` and `cursor`. Start with `after=0`. Use the returned cursor unchanged to fetch the next page. `limit` defaults to 64 and ranges from 1 to 64. A page returns the first `limit` remaining items, or all remaining items when fewer exist. Nonnegative integer cursors MUST fit within 53 bits. Cursors are scoped to a method, target or kind, and stable authorized view. Reset them when changing view. [Pending requests](#61-requests-and-responses) use a separate live list with UUID anchors.

`context.follow` and `events.read` accept `wait_ms` from 0 to 15000, default 0. If no item is available, wait up to this interval for a change. Reissuing the call with the returned cursor forms a subscription. An empty page leaves the cursor unchanged. The server MUST avoid a gap between reading the current state and waiting for a change. Use a local timeout greater than the requested wait. Clients SHOULD save their last processed position and tolerate replay.

| Method | Parameters beyond target | Semantics |
| --- | --- | --- |
| `resources.list` | `kind`, optional `after`, `limit` | No target. Stable insertion order within the kind. Each record contains `ref` and an optional display `label` up to 256 UTF-8 bytes. |
| `context.follow` | Optional `after`, `limit`, `wait_ms` | Each visible execution is appended once, in registration order. Both the context and each disclosed execution must be visible. A completed execution stays in the group. |
| `execution.get` | None | Returns `ref`, `state`, `cursor`, `modes`, `allowed` and `observations`. May include visible `agent` and `context` references with discovery rights. |
| `events.read` | Optional `after`, `limit`, `wait_ms` | Returns execution events strictly after the supplied sequence and a `closed` flag. |

Catalog and membership cursors count visible entries. An execution snapshot's cursor is the last event sequence included in its state. Use this as `after` to follow from the snapshot. A mode in `modes` describes technical support. A mode in `allowed` also requires a live execution and caller permission. Neither field guarantees admission of a future request.

Each event carries `seq`, UTC timestamp `at`, `type` and an object `data`. Sequence numbers increase by one per execution. There is no global order across authorities. Adapter event names use the resource ID alphabet and MUST NOT use the reserved `execution.`, `operation.` or `progress.` prefixes. Event data is limited to 8192 compact UTF-8 JSON bytes. Wall clocks do not determine ordering.

An event page is `closed` only when the execution is terminal and the caller has read through the terminal event. A host may retain a suffix. If an event was lost before the requested page, return `-32005` with `earliest` and `cursor`. The caller can fetch a snapshot or explicitly acknowledge the gap by reading after `earliest - 1`. Never present a truncated history as complete.

### 4.2 Observation families

`observations` lists the distinct families an execution supports, drawn from `operations` and `progress`. It may be empty. Support alone grants no access. Hosts MUST declare the corresponding family before publishing any event in the table below. Clients may ignore unfamiliar adapter events.

| Event | Required `data` | Meaning |
| --- | --- | --- |
| `operation.requested` | `operation_id`, `kind` | A proposed action, possibly awaiting permission. |
| `operation.started` | `operation_id`, `kind` | The runtime confirmed execution began. |
| `operation.ended` | `operation_id`, `kind`, `outcome` | The operation ended. An optional `artifact` names an immutable artifact already published by this execution. |
| `progress.updated` | `text` | A public progress claim, 1–2048 UTF-8 bytes, subject to the event size limit. It creates no message or reply right. |

An operation ID is opaque, follows the resource ID grammar and identifies one activity inside its execution. It cannot be targeted for intervention. The `kind` is fixed for that ID and is one of `read`, `search`, `write`, `execute`, `interact`, `delegate` or `other`. For each operation, hosts MUST report only witnessed stages, at most once each in the order above. Any stage may be absent. A denial can end a call before it starts. Parallel calls need distinct IDs.

An outcome is `succeeded`, `failed`, `denied`, `cancelled` or `unknown`. Use `unknown` when the end is confirmed but the result is uncertain. Completion alone establishes neither a side effect nor task success.

With `observe.events` in addition to `observe.status`, the snapshot includes these details at the same `cursor`.

- For `operations`, `open_operations` lists the first 64 operations without an observed end, in first-observed order. Each contains `operation_id`, `kind` and latest `phase` (`requested` or `started`). `operations_truncated` is true if more remain. Even after termination, a missing end does not prove an operation is still running.
- For `progress`, `progress` holds the latest `{"text":"…"}` if one was published.

Hosts MUST omit these details for status-only readers. A shared event stream exposes the same data to all authorized event readers. Keep private questions, credentials, native identifiers and restricted content out of events, including names and references. An artifact ID grants no right to retrieve its contents. Never hide individual rows while preserving a shared contiguous cursor.

## 5. Intervention

An implementation MUST route unsolicited input into active work through the corresponding intervention authorization even when a higher layer labels the payload a message or reply. A conversation link alone grants no access. Section 6 defines the separate authorization for a solicited response. Starting a later execution and assigning experiment budgets remain application decisions.

A caller explicitly chooses an action and a specific execution. A host MUST reject substitutions, including a later execution in the same context. A native adapter MUST bind the target at the point of effect, using a native target check or an exclusive execution handle. A prior status check alone is insufficient. If the adapter cannot ensure isolation, omit that mode.

```json
{
  "jsonrpc": "2.0",
  "id": "rpc-12",
  "method": "intervention.submit",
  "params": {
    "target": {"authority":"7807ca43-432c-4d38-a01b-df9b63f987e7","kind":"execution","id":"e7"},
    "id": "7300d759-b023-4e3f-8766-d7dc6f046ea2",
    "mode": "steer",
    "text": "Check the units before saving."
  }
}
```

- `steer` requires nonempty `text` up to 8192 UTF-8 bytes. It offers input to this execution only. There is no guarantee about the current token, inference or outcome.
- `interrupt` forbids `text`. It requests an end to this execution. The adapter MUST NOT append feedback or start another execution. At most one interrupt remains pending per execution.
- Each submit has a client-generated canonical UUID `id` distinct from the RPC ID. Reserve it atomically before dispatch. For the same target, principal, intervention ID and identical payload, return the existing receipt without dispatching again, even after termination. Conflicting reuse is an error. A new request for ended work is stale.
- Keep retry history while the target is addressable. If this history cannot be restored, retire the identity. After an ambiguous timeout, query or retry with **the same** target and intervention ID. Do not assume failure.
- Steering dispatch follows admission order per execution. An interrupt can race a pending steer. Before dispatch, recheck the original target. The reference host bounds combined intervention and response receipts at 1024 per execution. Closing a peer does not cancel accepted work.

### 5.1 Receipts

Both methods return `{execution, id, mode, evidence, closed}`. `intervention.get` takes the target, intervention `id` and optional `after` and `wait_ms`. Here `after` counts already seen evidence records. A wait ends on new evidence, receipt closure or deadline. The result always contains the full evidence sequence.

Each evidence record contains `stage`, UTC `at` and nondecreasing integer `elapsed_ms` from admission on the owner's monotonic clock. `accepted` is first. The server MAY skip unobserved intermediate stages. It MUST NOT synthesize evidence to fill gaps or regress when a native acknowledgment arrives late.

| Stage | What the owner can establish |
| --- | --- |
| `accepted` | The authority admitted this exact intervention. |
| `acknowledged` | The native runtime acknowledged the targeted request. A transport write alone is insufficient. |
| `delivered` | A matching execution input was echoed or consumed. For steering or nonblocking responses. |
| `model_visible` | A trusted observer saw the input included in a model request. For steering or nonblocking responses. This proves no behavioral outcome. |
| `interrupted` | The targeted execution reached an interrupted terminal state after dispatch. This observation alone cannot prove sole causation. |
| `rejected` | The native target definitively refused the admitted request. |
| `stale` | The opportunity ended before dispatch or the interrupt lost a race with normal completion. |
| `unknown` | The outcome could not be established. |

`closed` means no further evidence is expected. A delivered steer may close at execution end without a `model_visible` observation. Otherwise `model_visible`, `interrupted`, `rejected`, `stale` and `unknown` close a receipt. Definitive delivery cannot be overwritten by negative evidence. Terminal execution evidence and receipt closure are independent of HTTP, socket or RPC success.

## 6. Optional host features

`artifacts.list` takes optional `after` and `limit`. `artifacts.read` takes the artifact `id` and returns `{"text":"…"}`. The reference binding exposes only host-published immutable, nonempty text up to 65536 UTF-8 bytes per artifact. IDs follow the resource ID grammar. They MUST NOT resolve arbitrary filesystem paths.

### 6.1 Requests and responses

`requests.list` returns up to 16 authorized, pending items, prioritizing blocking requests. The result contains only `items`, in creation order within each priority. Each entry carries a UUID `id`, `kind`, `prompt` and boolean `blocking`. Only the execution owner creates requests and chooses their waiting behavior.

Start without `after`. To continue, pass the last visible request UUID as `after`. Optional `wait_ms` (0–15000, default 0) waits for a nonempty page, execution end or timeout. Return `-32002` if the anchor is no longer visible or the visible IDs ahead of it change while waiting. Clients SHOULD restart at the first page on this error and refresh it periodically. A new blocking request can move ahead of the anchor between calls.

| Kind | Blocking | Semantics |
| --- | --- | --- |
| `approval` | Always true | The protected operation waits for an explicit decision. A boolean false denies the operation. |
| `input` | true | A caller awaits the answer on its original request. Other operations can continue independently. |
| `input` | false | Work continues while the owner offers one reply to a specific principal. No answer is required for completion. |

`blocking` describes the dependency of the requesting operation. It does not suspend the peer, connection, or whole execution. An adapter MUST preserve native permission decisions and waits. It MUST NOT resolve an approval as a side effect of a message, timeout, disconnect, or empty input. Native tools with structured answers can continue on their original native channel.

`requests.respond` requires `target`, `id` and `answer`. Input takes nonempty text. Approval takes a boolean. Prompts and text answers have an 8192-byte UTF-8 limit. The owner MUST verify the exact execution, scope, allowed principal and answer type before consuming a request. At most one concurrent response succeeds. Expired, answered or unknown requests return `-32002`. An execution's end retires all pending invitations. Unanswered invitations MUST NOT hold the execution open.

For a blocking request, success is `{"resolved":true}`. For a nonblocking request it additionally contains a `receipt` with `mode: "response"` and the request UUID as its ID. Resolution consumes the invitation and admits a targeted answer. It cannot promise native acceptance or model visibility. The handler MUST enforce the original target at the point of effect. If the execution ends after admission but before dispatch, the receipt closes as `stale`. Never transfer the answer to a new turn.

`requests.receipt` takes the same parameters as `intervention.get`, with the original request UUID. Use this method after a lost reply. The evidence and wait semantics follow section 5.1 for text input. A response neither requires nor grants `intervene.steer`. `intervention.submit` MUST reject mode `response`. The application sets budgets and decides when to open a request. A message alone cannot authorize a response.

### 6.2 Agent messages

`messages.send` takes an agent `target`, a client-generated canonical UUID `id`, nonempty `text` up to 8192 UTF-8 bytes and an optional `context` reference at the same authority. The host derives the sender from the authenticated principal. Inbox partitions are local to the recipient and exact context. Omission selects a separate unscoped partition. It is never a wildcard.

- The recipient MUST enable the partition. Require `message.send` and access to the agent. A scoped send also requires access to the context. An unscoped send also requires `message.send_unscoped`. Never widen a grant by dropping a context.
- After admission, echo the agent `target` and message `id` with `accepted` set to true. This confirms inbox acceptance alone. It grants no reply right, exposes no private execution reference and makes no claim about model input. Storage, reading and wake-up policy remain local.
- Deduplicate atomically by authenticated sender, recipient and message ID across partitions. An identical authorized retry returns the same acknowledgement without another enqueue. Changing text or context under that key returns `-32004`. The reference host retains up to 1024 messages per partition, including read mail.
- The recipient may explicitly read mail. Injecting unsolicited mail into active work requires a separate [steer](#5-intervention). Only the receiving host selects the execution. It MUST match the recipient and exact context, including absence of context. Both original and current sender grants MUST permit that send and steering on that execution. The host MUST NOT substitute its own privileges. The wire exposes no inbox read or forwarding method.
- Before forwarding, atomically bind the message to one execution and a separate intervention UUID. All retries reuse both. Never infer a target from activity, switch targets after rejection, or replay to a successor after expiry or an unknown outcome. If the binding is lost, stop automatic retries.

### 6.3 Upgrade from 0.2

Upgrade both peers together. Discovery and `hello` require `0.3`. Snapshots now require `observations` even when empty. Rename custom events using the newly reserved prefixes. Agent messaging is opt-in. Existing request and reply semantics remain in force.

## 7. Error codes and conformance

| Code | Meaning |
| --- | --- |
| `-32000` | Initialization required, repeated or incompatible |
| `-32001` | Denied or unavailable |
| `-32002` | Target, request or request anchor stale |
| `-32003` | Unsupported intervention mode |
| `-32004` | Conflicting ID or outstanding interrupt |
| `-32005` | Event retention gap |
| `-32006` | Admission limit reached |

See [framing errors](../docs/transport.md#concurrent-work) for standard JSON-RPC errors. Use `-32602` for a malformed parameter or future cursor. Implementations MUST check permissions before disclosing state.

An observable host supports initialization, execution status and event reads, subject to grants. Resource discovery, contexts, intervention, observation families, agent messages, artifacts and pending requests are independently optional. A host supporting an intervention mode implements both submit and receipt query. An unsupported optional method may return `-32601`. The SDK exposes all methods and defaults to granting none. A client implements the methods it uses and denies ungranted reverse calls.

A conforming implementation should validate the [example frames](vectors.json) and exercise at least target rollover, replay after disconnect, lost event history, isolated grants and terminal races. Messaging hosts should also test duplicate mail, scoped recipients and concurrent forwarding. The [reference tests](../tests/) cover those invariants. Protocol version `0.3` covers this specification and binding. SDK patch releases use the independent `0.3.x` version line.
