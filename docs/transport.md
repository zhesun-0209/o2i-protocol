# O2I v0.3 · Duplex stream binding

This binding carries [JSON-RPC 2.0](https://www.jsonrpc.org/specification)
objects over an ordered, reliable byte stream. Both sides may issue requests
on the same connection. The side that opened the stream has no special
permission to observe or intervene.

A transport supplies the stream and its trust boundary. For example, a local
deployment can use a protected Unix socket. A remote deployment must provide an
authenticated, confidential channel and bind the peer to the expected authority.
Finding an address or reading an identifier from a frame proves no identity.

## Framing

- Write one UTF-8 JSON object followed by one LF byte. Escape line breaks inside
  strings. A JSON payload may occupy up to 1,048,576 bytes, excluding LF.
- Read to LF, regardless of packet boundaries. Close the stream on an oversized
  input or EOF inside a frame. Never dispatch a partial object.
- Reject duplicate member names, unpaired Unicode surrogates and non-finite
  numbers. The reference implementation supports a maximum of 64 levels below
  the root value and reads floating-point numbers as binary64.
- Batch arrays are outside the binding. Each request, reply or error has its
  own frame.

## Request and reply shapes

All envelopes carry `"jsonrpc":"2.0"`. Only the members shown in this table
are allowed in addition to that version field.

| Envelope | Members |
| --- | --- |
| Request | `id`, `method`, `params` |
| Success | `id`, `result` |
| Error | `id`, `error` |

The method is a nonempty string outside the reserved `rpc.` namespace.
Both `params` and `result` are objects, including `{}` when empty.
An `error` carries an integer `code`, a string `message` and optional JSON
`data`. A reply repeats the request ID exactly. Parse and envelope errors use
`null` when the receiver cannot identify a valid request.

Each sender chooses its own request IDs. Use strings of 1–128 Unicode scalar
values and a fresh ID for each request on a connection. The two directions can
independently use the same ID. A duplicate ID among outstanding requests from
one sender closes the stream to prevent ambiguous replies.

All O2I v0.3 methods require an ID. O2I connections ignore incoming notifications
without invoking an operation. The Python transport also supports ordered
notifications for other profiles. Its O2I binding disables that facility.

## Concurrent work

Continue reading frames while handlers run. A handler may call the other peer,
even if that peer is already waiting for a response. Replies may arrive in any
order. Correlate them by direction and request ID. Frame order alone conveys
neither execution order nor the effect of an intervention.

A peer supports up to 64 concurrent requests in each direction. The receiver
can reject additional work with `-32099`. Keep at least one slot available for
interactive work when issuing long polls.

| Code | Meaning |
| --- | --- |
| `-32700` | Invalid JSON or UTF-8 |
| `-32600` | Invalid request envelope or batch |
| `-32601` | Unknown method |
| `-32602` | Invalid parameters |
| `-32603` | Internal handler error, with implementation details withheld |
| `-32098` | Locally generated payload exceeds the frame limit |
| `-32099` | Too many requests in flight |

A malformed response closes the stream without an error reply. Ignore
well-formed replies whose ID is no longer outstanding.

## Deadlines and disconnection

A local timeout or cancelled wait abandons the reply. The remote operation may
already have taken effect. A new RPC ID cannot provide idempotency across a
retry. Use the operation's own identity when checking its outcome.

The Python `Peer` uses a 30-second default call deadline. Passing `timeout=None`
disables it. Open [asyncio streams](https://docs.python.org/3/library/asyncio-stream.html)
with `limit=MAX_FRAME_BYTES` on both sides. Closing a peer fails outstanding
calls with `ConnectionError` and cancels connection-local handler tasks. Keep
the execution lifecycle independent from those tasks. Losing a connection
provides no evidence that an execution has ended.
