# Build an observation-only adapter

Start with one native run and one signal you can verify. This example binds a command runner that reports a run ID, a unique attempt ID and a process exit code. An authorized peer can see which operations failed. Commands, paths, output and native IDs stay on the host.

## 1. Install the CLI

From the O2I checkout on Linux or macOS, use Python 3.11 or later in a fresh virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
cd "$(mktemp -d)"
```

## 2. Bind one native run

Save this as `runner.py` in the temporary directory. The adapter translates completed attempts. The `bind` fixture supplies synthetic callbacks for the checker.

```python
from contextlib import asynccontextmanager
from uuid import uuid4


class Runner:
    def __init__(self, owner, agent, context, run_id):
        self.execution = owner.start(agent, context, observations=("operations",))
        self.run_id = run_id
        self.seen = set()

    def on_exit(self, run_id, attempt_id, code):
        if run_id != self.run_id or self.execution.state != "active":
            return
        if attempt_id in self.seen or type(code) is not int:
            return
        outcome = "succeeded" if code == 0 else "failed"
        self.execution.operation(uuid4().hex, "execute", "ended", outcome=outcome)
        self.seen.add(attempt_id)


@asynccontextmanager
async def bind(owner, agent, context, calls):
    runner = Runner(owner, agent, context, "run-1")
    runner.on_exit("another-run", "step-1", 0)
    runner.on_exit("run-1", "step-1", 1)
    runner.on_exit("run-1", "step-1", 1)  # Replay.
    _, result = runner.execution.events
    if result["type"] != "operation.ended" or result["data"]["outcome"] != "failed":
        raise ValueError("Expected one failed operation")
    yield runner.execution
```

An operation can first appear at its end. The host has no evidence of when it started. The fixture yields an active execution because a failed command can be followed by a successful retry. The checker closes the run. No control methods are registered, so `calls` stays empty.

## 3. Check your adapter

```sh
PYTHONPATH="$PWD" o2i check --adapter runner:bind
```

Expect `PASS` for identity, events and isolation. Both `steer` and `interrupt` should be `UNSUPPORTED`. Control receipts, replay, stale interventions and native effects remain `UNVERIFIED`. The fixture itself checks duplicate observation handling. See [checker coverage](conformance.md) for details.

## 4. Connect the real runner

Create a fresh `Runner` for each native run. Give an authorized observer [read access](python.md) to `runner.execution.ref`. Forward validated integer exit codes to `on_exit` on the authority's event loop, with a distinct attempt ID for each retry. When the **run** ends, call `runner.execution.finish()` on success or `runner.execution.finish("failed")` on failure. A disconnected stream alone cannot establish either outcome.

Before adding controls, test two overlapping runs and a late callback against your real runtime. Advertise only controls the host can direct to the original run. See [existing bindings](adapters.md).
