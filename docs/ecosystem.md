# When to add an SDK or adapter

## TypeScript decision for 0.3

**Keep one maintained SDK in Python for now.** Use the [Node.js peer](../examples/peer.mjs) as an independent test of the wire format. It connects over a [Unix socket](https://nodejs.org/docs/latest-v22.x/api/net.html#ipc-support), follows a context, reads progress, retries an inbox message and checks the receipt for a steer or a one-time reply.

The example waits for one reply at a time. If a host sends a request while the client waits for events, the example will misinterpret that request as a reply. A general peer needs [duplex dispatch](transport.md), including concurrent calls, separate grants in each direction and recovery after a lost reply. Type declarations alone cannot provide those behaviors.

Revisit a TypeScript package when **two independent integrations** need the same Node implementation, or **one concrete host** must bind to a native JavaScript execution handle in-process and cannot run a Python companion. Record the blocked integration and a failing example. Start with the smallest shared feature. Add authority support when a real integration needs to host work.

Before publishing a full SDK, name a maintainer and run both Node-to-Python and Python-to-Node in CI. Test a reverse call during a pending read, out-of-order replies, reconnect with the same action ID and access denied in only one direction. The [current tests](../tests/test_node.py) cover two Node-to-Python flows.

## What changes with a release?

| Change | Evidence to include |
| --- | --- |
| Wire behavior | A minimal exchange showing the ambiguity, updated [specification](../spec/README.md), [schema](../spec/schema.json), positive and negative [vectors](../spec/vectors.json), and a behavioral test. For incompatible changes, provide a new wire version and migration example. Test that mismatched peers reject initialization without downgrading. |
| New adapter | Specify the native execution boundary. Run the [checker](conformance.md) on a disposable fixture and the [adapter tests](compatibility.md#review-an-adapter-change) against a pinned runtime. Record unverified capabilities separately. |
| Upstream upgrade | Replay identical probes on the previous pin and the candidate. Compare observations, allowed actions and the strongest receipt each native signal supports. Keep the previous pin or disable any mode whose guarantee regresses. |

For each control, place **E1 and E2** in the same context. Exercise both parallel work and immediate succession. Delay an E1 decision until E1 ends, then verify E2 receives nothing. Retry an accepted ID and count native effects. Confirm cancellation from a terminal signal. Verify an observer cannot inject input and that denied or unclassified operations trigger no correction.

Use the same [Reviewer](reviewer.md) across bindings. [OpenAI Agents](agents.md) confines input to one run but acknowledges only queue admission. [Claude Code](adapters.md) omits steering because unread input could reach later work.

## Candidates for native probes

These are documentation leads. Neither binding has been verified here.

- [Pi](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/sdk.md#prompting) distinguishes queued input from input consumed by an extension. Test retries through `agent_settled` and check for leftover input after cancellation before offering steering.
- [OpenCode](https://opencode.ai/docs/build/sdk/) exposes session prompts and an event stream. First correlate events across concurrent sessions. Require a target check or an exclusive run handle before exposing controls. Closing a stream proves only that observation stopped.
