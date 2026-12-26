# Observation-to-Intervention Protocol · 0.1

**Wire version `0.1` · Initial public specification**

An O2I participant can join work that another participant started, observe its progress and request a change to **that exact execution**. The host keeps control of execution, credentials and memory. Peers can play both roles on the same connection.

[Frame schema](schema.json) · [Test vectors](vectors.json) · [Stream binding](../docs/transport.md) · [Local discovery](../docs/discovery.md) · [TLS](../docs/tls.md)

The keywords MUST, MUST NOT, SHOULD and MAY have their [BCP 14 meaning](https://www.rfc-editor.org/rfc/rfc8174). This document defines semantics. The schema defines parsed frame shapes. A conforming implementation enforces both, including checks that a schema cannot express.

## 1. Identity

| Concept | Meaning |
| --- | --- |
| Authority | Logical owner of a namespace. It assigns references, resolves them, enforces access and reports authoritative state. |
| Agent | Optional identity of the entity doing work. It may work in several contexts. |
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
- Each execution has zero or one agent and zero or one context. Both associations are fixed for that execution. Contexts can include parallel executions and different agents. Context membership conveys no memory, prompt access, or authority to act. Cross-authority membership writes are outside 0.1.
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
| `version` | `"0.1"` |
| `authority` | Connector's claimed routing ID |
| `target` | Expected listener authority ID |
| `token` | A per-caller bearer credential, 32–128 characters from the URL-safe Base64 alphabet without padding |

The listener verifies the version, target and credential and replies with `{"version":"0.1","authority":"<listener UUID>"}`. The connector MUST check both fields before issuing operations or serving reverse calls. On failure, discard the connection. Do not send the credential to another candidate. Repeating `hello` on the same connection is invalid.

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
| `requests.list`, `requests.respond` | `respond.input` or `respond.approval` | Pending requests or confirmation |

Scopes are independent. A missing or hidden target and an unauthorized request share the same denial. Implementations SHOULD filter private material before publication, limit retained data and avoid disclosing ungranted relationships. The reference SDK fixes grants per connection. Close affected connections to revoke existing sessions.

## 4. Observation

Except for `hello` and `resources.list`, every method takes `target`, a full object reference. Only `context.follow` uses a context target. The others require an execution. Never infer a target from a mutable "current" or "latest" alias.

### 4.1 Paging and subscriptions

All pages have `items` and `cursor`. Start with `after=0`. Use the returned cursor unchanged to fetch the next page. `limit` defaults to 64 and ranges from 1 to 64. A page returns the first `limit` remaining items, or all remaining items when fewer exist. Nonnegative integer cursors MUST fit within 53 bits. Cursors are scoped to a method, target or kind, and stable authorized view. Reset them when changing view.

`context.follow` and `events.read` accept `wait_ms` from 0 to 15000, default 0. If no item is available, wait up to this interval for a change. Reissuing the call with the returned cursor forms a subscription. An empty page leaves the cursor unchanged. The server MUST avoid a gap between reading the current state and waiting for a change. Use a local timeout greater than the requested wait. Clients SHOULD save their last processed position and tolerate replay.

| Method | Parameters beyond target | Semantics |
| --- | --- | --- |
| `resources.list` | `kind`, optional `after`, `limit` | No target. Stable insertion order within the kind. Each record contains `ref` and an optional display `label` up to 256 UTF-8 bytes. |
| `context.follow` | Optional `after`, `limit`, `wait_ms` | Each visible execution is appended once, in registration order. Both the context and each disclosed execution must be visible. A completed execution stays in the group. |
| `execution.get` | None | Returns `ref`, `state`, `cursor`, `modes` and `allowed`. May include visible `agent` and `context` references with discovery rights. |
| `events.read` | Optional `after`, `limit`, `wait_ms` | Returns execution events strictly after the supplied sequence and a `closed` flag. |

Catalog and membership cursors count visible entries. An execution snapshot's cursor is the last event sequence included in its state. Use this as `after` to follow from the snapshot. A mode in `modes` describes technical support. A mode in `allowed` also requires a live execution and caller permission. Neither field guarantees admission of a future request.

Each event carries `seq`, UTC timestamp `at`, `type` and an object `data`. Sequence numbers increase by one per execution. There is no global order across authorities. Adapter event names use the resource ID alphabet and MUST NOT use the reserved `execution.` prefix. Event data is limited to 8192 compact UTF-8 JSON bytes. Wall clocks do not determine ordering.

An event page is `closed` only when the execution is terminal and the caller has read through the terminal event. A host may retain a suffix. If an event was lost before the requested page, return `-32005` with `earliest` and `cursor`. The caller can fetch a snapshot or explicitly acknowledge the gap by reading after `earliest - 1`. Never present a truncated history as complete.

## 5. Intervention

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
- Steering dispatch follows admission order per execution. An interrupt can race a pending steer. Before dispatch, recheck the original target. The reference host rejects new submissions after 1024 unique admissions to one execution. Closing a peer does not cancel accepted work.

### 5.1 Receipts

Both methods return `{execution, id, mode, evidence, closed}`. `intervention.get` takes the target, intervention `id` and optional `after` and `wait_ms`. Here `after` counts already seen evidence records. A wait ends on new evidence, receipt closure or deadline. The result always contains the full evidence sequence.

Each evidence record contains `stage`, UTC `at` and nondecreasing integer `elapsed_ms` from admission on the owner's monotonic clock. `accepted` is first. The server MAY skip unobserved intermediate stages. It MUST NOT synthesize evidence to fill gaps or regress when a native acknowledgment arrives late.

| Stage | What the owner can establish |
| --- | --- |
| `accepted` | The authority admitted this exact intervention. |
| `acknowledged` | The native runtime acknowledged the targeted request. A transport write alone is insufficient. |
| `delivered` | A matching execution input was echoed or consumed. Steering only. |
| `model_visible` | A trusted observer saw the input included in a model request. Steering only. This proves no behavioral outcome. |
| `interrupted` | The targeted execution reached an interrupted terminal state after dispatch. This observation alone cannot prove sole causation. |
| `rejected` | The native target definitively refused the admitted request. |
| `stale` | The opportunity ended before dispatch or the interrupt lost a race with normal completion. |
| `unknown` | The outcome could not be established. |

`closed` means no further evidence is expected. A delivered steer may close at execution end without a `model_visible` observation. Otherwise `model_visible`, `interrupted`, `rejected`, `stale` and `unknown` close a receipt. Definitive delivery cannot be overwritten by negative evidence. Terminal execution evidence and receipt closure are independent of HTTP, socket or RPC success.

## 6. Optional host features

- `artifacts.list` takes optional `after` and `limit`. `artifacts.read` takes the artifact `id` and returns `{"text":"…"}`. The reference binding exposes only host-published immutable, nonempty text up to 65536 UTF-8 bytes per artifact. IDs follow the resource ID grammar. They MUST NOT resolve arbitrary filesystem paths.
- `requests.list` returns `items` with at most 16 visible pending records, each with a UUID `id`, `kind` and `prompt`. `requests.respond` requires the exact target, request `id` and `answer`. An `approval` takes a boolean, an `input` takes nonempty text. Prompts and text answers have an 8192-byte UTF-8 limit. A successful response is `{"resolved":true}`. Resolve once only. Ended, expired or answered requests cannot be reused. Timeouts and disconnections MUST NOT grant approval.

## 7. Error codes and conformance

| Code | Meaning |
| --- | --- |
| `-32000` | Initialization required, repeated or incompatible |
| `-32001` | Denied or unavailable |
| `-32002` | Target or request stale |
| `-32003` | Unsupported intervention mode |
| `-32004` | Conflicting ID or outstanding interrupt |
| `-32005` | Event retention gap |
| `-32006` | Admission limit reached |

See [framing errors](../docs/transport.md#concurrent-work) for standard JSON-RPC errors. Use `-32602` for a malformed parameter or future cursor. Implementations MUST check permissions before disclosing state.

An observable host supports initialization, execution status and event reads, subject to grants. Resource discovery, contexts, intervention, artifacts and pending requests are independently optional. A host supporting an intervention mode implements both submit and receipt query. An unsupported optional method may return `-32601`. The SDK exposes all methods and defaults to granting none. A client implements the methods it uses and denies ungranted reverse calls.

A conforming implementation should validate the [example frames](vectors.json) and exercise at least target rollover, replay after disconnect, lost event history, isolated grants and terminal races. The [reference tests](../tests/) cover those invariants. Protocol version `0.1` covers this specification and binding. SDK patch releases use the independent `0.1.x` version line.
