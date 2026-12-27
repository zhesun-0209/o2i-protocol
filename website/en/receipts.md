# Four kinds of evidence for one steer

The native call returned successfully, yet the agent appears to be following its previous plan. Start by asking where each timestamp came from.

## From admission to model input

Suppose a reviewer asks the writer to switch to Celsius. An adapter can report four observations along the way. Each stage needs its own evidence.

| Stage | What it establishes |
| --- | --- |
| `accepted` | The authority admitted this operation on its target |
| `acknowledged` | The native runtime acknowledged the targeted request |
| `delivered` | The target echoed or consumed a matching input |
| `model_visible` | A trusted observer saw the input included in the relevant model request |

An echo can precede the RPC response. A receipt may omit stages and close at `delivered`. The `closed` flag only signals that no more evidence is expected. Read the final stage as well.

## Why the message ID matters

Two people can send the same sentence twice. History may also surface it in a later request. A text match would let an earlier occurrence stand in for the second request. The Codex adapter checks the thread, turn and native input ID together.

Keep the clock origins explicit. Protocol `elapsed_ms` begins at authority admission. Application queuing and decision time need their own instrumentation. Subtracting timestamps from different origins can create a misleading latency estimate.

## Run the two probes

Install the test dependencies and the local Codex CLI first. This test uses temporary home directories, a real CLI and a local fixture.

```sh
O2I_TEST_CODEX=1 python -m pytest -q tests/test_codex_live.py
```

The `echo-only` condition leaves the request body unexamined. A matching echo establishes delivery. The `request-witness` variant creates a unique marker for the test and inspects the next model request. It checks the thread, turn and exactly one matching input before reporting model visibility.

## Check the artifact separately

Read the published report to check its number and unit. The model may have received the instruction and still produced an incorrect report. That check belongs in the application. A protocol receipt preserves the delivery evidence.

[Native probe](../../tests/test_codex_live.py) · [Adapter evidence boundaries](../../docs/adapters.md)
