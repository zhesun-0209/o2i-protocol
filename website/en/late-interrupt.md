# When an interrupt arrives one turn late

A reviewer spots a problem in the first draft. By the time it decides to stop the writer, the next revision is underway. Which draft does a session-wide stop button affect?

## Reproduce the race

In the [local demo](guide.md), the writer registers E1 before the reviewer joins. The reviewer sees a draft in Fahrenheit and requests Celsius. Both parties can initiate requests on one connection. Look at what happens to each target.

<!-- LAB -->

The demo makes the ordering deterministic. The reviewer waits until the context yields E2 before it tries to stop E1. That puts a successor in flight every time, without relying on a lucky sleep duration.

## A preflight check leaves a gap

Consider an adapter that checks whether E1 is active and then asks the native client to stop whatever is running. If E1 ends between those two calls, the stop may hit E2.

Keep the original target through the point of effect. The Codex adapter passes the original thread and turn IDs for interruption and `expectedTurnId` for steering. An exclusive handle serving exactly one execution can provide the same boundary. If neither is available, omit the mode.

## A retry has its own identity

| Operation | Expected result |
| --- | --- |
| First submission of a new interrupt after E1 ends | Rejection with `-32002` |
| Same principal, operation ID and payload | The existing receipt while addressable |
| Same ID with a different payload | Conflict with `-32004` |
| Admitted interrupt loses a race to normal completion | Receipt may close as `stale`, work stays completed |

Keep the original intervention ID when retrying. The JSON-RPC envelope ID only pairs one call with its response. A timeout on the calling side leaves the outcome unresolved.

## Test an adapter

Advance to a successor before delivering a new request aimed at the predecessor. Check the rejection and separately verify the successor is still active. Then target that successor and confirm its terminal state.

```sh
python -m pip install -e '.[test]'
python -m pytest -q tests/test_runtime.py tests/test_local.py
```

Inspect the [two-process demo](../../src/o2i/demo.py) and [runtime](../../src/o2i/runtime.py). A stopped turn gives no rollback guarantee. Verify the lifetime of external processes separately.
