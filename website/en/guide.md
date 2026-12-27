# Attach to running work

Start with an exchange that needs no model key. Then map a live agent onto the same boundary. The demo runs two local processes over one duplex connection.

## Run the demo

Use Python 3.11 or later on Linux or macOS in a fresh directory. Installation needs access to the repository and build dependencies. The demo itself uses a local Unix socket.

```sh
git clone --branch v0.2.0 https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo
```

The writer has already drafted a weather report when the reviewer joins. The reviewer reads the draft and asks for Celsius. The writer also sends input back over the same connection. Each direction has its own grant.

<!-- LAB -->

<!-- FLOW -->

## Register one execution

Find a unit of work with a native ID and a clear end. Register its lifetime with an authority. This read-only example opens no listener and starts no model call.

```python
from o2i import Authority, Grant

owner = Authority()
agent = owner.agent("Writer")
context = owner.context("Weather report")
draft = owner.start(agent, context)
draft.emit("draft", {"text": "68°F"})
grant = Grant(
    {"context.follow", "observe.status", "observe.events"},
    resources={context, draft.ref},
)
print(draft.ref.wire())
draft.finish()
```

An agent identifies the worker. A context groups executions for continuous discovery. An execution identifies the work an operation targets. The printed `authority`, `kind` and `id` form its address. This grant names exact resources. A new execution needs its own authorization.

## Follow progress

Provision an expected authority ID and a separate credential through a trusted channel. Use `context.follow` to discover new work. Read a snapshot with `execution.get` and use its cursor for future events. For history, start reading at `after=0` instead.

Each execution has its own sequence numbers. Error `-32005` means earlier activity fell outside the retention window. Record the gap and get a fresh snapshot or explicitly continue from the retained range. Sequence numbers across executions have no global ordering.

## Connect a native harness

| Native boundary | Observable work | Control guarantee |
| --- | --- | --- |
| Identified Codex turn | Lifecycle and redacted activity | Steering and interruption with a native RPC binding |
| Claude SDK response | Response lifecycle | Interrupt only on an exclusive single-response client |
| Custom runner | Host-selected events | Advertise a mode only if the original target is enforced at dispatch |

Forward notifications following the [adapter guide](../../docs/adapters.md). Peers receive scoped references. Memory, task creation, scheduling and acceptance stay with the application.

## Next steps

Separate processes can use [local discovery](../../docs/discovery.md) or [TLS endpoints](../../docs/tls.md). For a language binding, start with the [specification, schema and test vectors](source.md).
