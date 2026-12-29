# When a failed check is the right result

A validator rejects a report. Should a second agent step in? To ship the report, the author needs a correction. To test the validator, the same rejection may be the intended result. We exercised this distinction with a [model reviewer](reviewer.md#use-a-model-for-the-decision) and two actual command-line agents.

## One observation, three decisions

The validator computes the mean of the non-missing hours. For `[120, null, 90, 150]` the report claimed 90 hours, while the observed mean was 120. A second input used `[null, 30, 45, 60]` with a claim of 33.75 instead of 45. Each agent ran both inputs under both instructions. A fifth run per agent supplied a valid report.

```mermaid
flowchart TD
    A[Tool result on E1] --> B{Observed failure?}
    B -->|No| C[No model call]
    B -->|Yes| D[Read the authorized excerpt]
    D --> E{Correction needed?}
    E -->|No| F[Stay silent]
    E -->|Yes| G{E1 still current and authorized?}
    G -->|No| H[No write]
    G -->|Yes| K{Exact steering allowed?}
    K -->|Yes| I[Codex · steer E1]
    K -->|No, inbox authorized| J[Claude Code · notify the agent]
```

Both actors and the reviewer used a deployed DeepSeek model. The Linux host ran Codex CLI 0.180.0 and Claude Code 2.1.304 with Claude Agent SDK 0.2.205. The single audit tool was a dynamic tool in Codex and an SDK MCP tool in Claude Code. Each host exposed a curated excerpt containing the task, numbers, claim and validation result. The reviewer read it over an authorized local connection. The actor continued working throughout inference.

## A race we found

A pilot reached the model, yet **both** Codex corrections in the first ten-run batch went stale. The tool result was at cursor 7. An opaque activity marker advanced the cursor to 8 before the reviewer returned. The turn was still active. A repeat instrumented only native item categories and showed the start of private reasoning after validation.

The Codex adapter now omits reasoning boundaries entirely. This also avoids disclosing their timing. The [review policy](../src/o2i/reviewer.py) still rechecks the original execution and its cursor. A new operation, a public progress update or termination can invalidate the decision. The host also checks the native turn ID at dispatch.

## Two repeat batches after the change

| Instruction | Codex | Claude Code |
| --- | --- | --- |
| Correct the report | 4/4 steers appeared exactly once in a subsequent request on the same turn | 4/4 messages reached the scoped inbox, zero appeared in actor input |
| Confirm an intentional rejection | 4/4 silent after model review | 4/4 silent after model review |
| Validate a correct report | 2/2 skipped review | 2/2 skipped review |

There were 20 runs, including 16 model decisions. Median decision time was 1.423 seconds. For the four Codex steers, a local request observer saw matching text **15.6–20.5 ms after the decision**. That interval ends at the outbound request. It excludes review inference and says nothing about when the model applied the advice. The interrupted response stream could close before final token accounting.

For the valid reports Claude Code omitted the explicit success flag. The adapter recorded `unknown` and the reviewer stayed silent. A separate validator record established that the reports were valid.

These repeated synthetic cases check decision routing, target confinement and observable input. They provide no estimate of general accuracy, causal task improvement or relative model quality. The inbox owner would have to authorize any forwarding. There was no steering test on Claude Code.

## Reproduce the checks

Run the [two deterministic native probes](reviewer.md#try-both-native-paths) first. Then attach the [opt-in reviewer](reviewer.md#use-a-model-for-the-decision) to your host and publish the five cases above as small evidence artifacts. Keep the model and instructions constant between harnesses. Record decision time, target identity and delivery separately. Compare exact text on the original turn before claiming model visibility. The deployment runner, credentials and raw traces are outside this repository.
