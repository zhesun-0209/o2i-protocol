# Check an O2I adapter

Run the packaged checker with Python 3.11+ on Linux or macOS. The two modes have different scopes. A disposable fixture exercises control paths. Inspection of an existing execution only reads its status and one event.

## Quick check

```sh
o2i check
o2i check --adapter reference --json
```

The built-in reference fixture uses a fresh authority and local callbacks. To exercise the Codex binding with a controlled RPC double, run this from a trusted repository checkout with O2I installed.

```sh
python -m o2i check --adapter examples.check_codex:bind --json
```

| Result | Interpretation |
| --- | --- |
| `PASS` | The named assertion held for this probe. |
| `FAIL` | A required assertion or the probe itself failed. The checker stops on first failure. |
| `UNSUPPORTED` | The execution did not advertise this control. |
| `UNVERIFIED` | The check did not run or the available evidence was insufficient. |

The process exits with 1 on a failed check and 0 otherwise. For CI, also require the expected mode and `PASS` for each capability your application depends on. The JSON report includes `wire`, `mode` and a `checks` object keyed by check name. An explicitly empty target or adapter argument fails the probe, so an empty environment variable cannot silently select the reference fixture. Keep reports together with the adapter and runtime versions under test.

**Evidence limits.** The checker always leaves `native_effect` unverified. A callback double can prove that a binding supplied the expected target. A real process, network or model can still behave differently. Run the [native probes](adapters.md#reproduce-the-integration-checks) to verify those boundaries independently.

## Test a third-party binding

Pass `--adapter package.module:factory` for a trusted, importable Python fixture. The checker runs the module with the caller's privileges and may submit steering and interrupt requests. Use a fresh, isolated test runtime with synthetic inputs. Never connect a fixture to a user's live work.

The [Codex example](../examples/check_codex.py) implements the complete contract.

1. Provide an asynchronous context manager `factory(owner, agent, context, calls)`. Create a new binding for the supplied identity and yield its active `Execution`. Clean up the native handle on exit.
2. In the native test double, check the real target ID or exclusive handle before recording a call. Append `(work.ref, "steer", text)` or `(work.ref, "interrupt", None)` to the shared `calls` list once per actual dispatch. Let the binding interpret the double's echo or stop evidence. The checker never reads the model's private state.
3. The checker submits duplicate requests, verifies receipt ownership, retries after termination and attempts a late operation after opening a successor. The second fixture uses the same agent and context. Its execution reference must be fresh. Return evidence promptly. Each receipt poll waits up to one second, and the overall probe has a 15-second timeout.

The fixture also checks that status-only readers cannot read events or control work, that the same ID at another authority cannot resolve locally and that ungranted work remains hidden. These exercise the SDK's authorization path. They cannot establish how another server maps its own credentials.

## Inspect a running host

A host implemented in any language can expose the [local transport](discovery.md). Use the expected authority UUID and a credential granted `observe.status` and `observe.events` on the exact execution. Provision `O2I_TOKEN` separately.

```sh
o2i check --authority "$AUTHORITY" --execution "$EXECUTION" --json
```

Optionally set `--directory` to the private runtime directory. The checker reads the snapshot, then requests a single event ending at the snapshot cursor. It checks the UTC timestamp, event name and payload against the declared observation families. At this cursor a progress update must match the snapshot and an ended operation must be absent from its open list. A valid retention gap leaves the event check unverified. A passing sample says nothing about earlier events or transitions. The checker never sends a message, answer or intervention, even with broader credentials. No event content appears in the report.

For a trusted, already connected local or TLS peer use `await o2i.check.inspect_execution(remote, target)` after importing `o2i.check`. It returns the check map and raises on malformed or inaccessible data. The checker samples a single execution and does not cover all protocol features. The [wire schema and vectors](../spec/README.md) remain the reference for frame validation.
