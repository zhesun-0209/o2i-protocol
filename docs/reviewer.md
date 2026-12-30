# One reviewer across harnesses

The [reference policy](../src/o2i/reviewer.py) watches one exact execution. It uses O2I events, grants, optional artifact reads and receipts. The policy uses only O2I client operations. The host owns the runtime and forwards its [native evidence](adapters.md).

## Try both native paths

From a checkout with Python 3.11+, Codex and Claude Code on the path, run the following in a disposable virtual environment.

```sh
python -m pip install -e '.[test]' 'claude-agent-sdk==0.2.205'
O2I_TEST_CODEX=1 O2I_TEST_CLAUDE=1 python -m pytest -v \
  tests/test_codex_live.py tests/test_claude_live.py -k reviewer
```

The two tests use real CLIs, isolated profiles, local model response fixtures and a second O2I authority over a Unix socket. No account credentials are required. The tools actually run.

| Probe | What the assertions establish |
| --- | --- |
| Codex | A command exits with code 9. The reviewer observes failure and submits one steer. A matching echo and exactly one copy of the feedback in the next model request on the original turn establish delivery and model visibility. |
| Claude Code | An SDK tool returns an explicit error. The reviewer sees failure and sends one note to the designated maintainer. The note enters the inbox and appears in neither model request. No intervention was submitted. |

These are integration checks. They do not measure whether guidance improves a model's work. See the [native harness tests](adapters.md#reproduce-the-integration-checks) for the broader suite.

## Follow a session

A [standalone Codex host](codex.md) prints a context ID. Run `o2i review "$AUTHORITY" --follow "$CONTEXT" --retries 2` to stay connected across turns. Start the reviewer while the host is idle when possible. Model initialization after a failure can consume the window in which a recommendation still applies.

With `--follow`, the reviewer starts a separate decision for each execution, prints its ID and reports a settled receipt on closure after a successful steer submission. It preserves the event cursor and the identity of its action when reconnecting to the same authority. The retry budget applies to the whole command. A new process needs an explicit `--after` count of completed executions to skip replay.

## Attach a separate process

The host supplies the expected authority UUID, execution ID and a credential through trusted channels. Give the reviewer `observe.status` and `observe.events` on that execution. The CLI reads the credential from `O2I_TOKEN`. It uses the [local private directory](discovery.md). Use the SDK for TLS connections.

```sh
# Read current observations once, without sending anything.
o2i review "$AUTHORITY" "$EXECUTION" --once

# Watch to completion. Permit a steer, or send a scoped note when steering is unavailable.
o2i review "$AUTHORITY" "$EXECUTION" --steer --notify "$AGENT" --context "$CONTEXT"
```

Use IDs from the same authority. A scoped note needs an enabled inbox and `message.send` on the exact recipient and context. Omitting `--context` requires the unscoped inbox and `message.send_unscoped` as well. A steer needs `intervene.steer`. A denied or ambiguous submission never causes an automatic second action. The two command lines represent separate runs. Reuse `--after SEQ` when resuming a previously processed stream.

The CLI prints a JSON line per observed failure or denial. An action such as `steer` reports submission, with its initial receipt. Check subsequent evidence with `remote.receipt(execution, id)`. An inbox acknowledgement alone establishes no execution effect. The CLI never grants an approval or issues an interrupt.

## Use a model for the decision

The [opt-in model example](../examples/llm_reviewer.py) uses a trusted Chat Completions endpoint. Install `python -m pip install '.[review]'` in a checkout. Provision `O2I_MODEL`, `O2I_BASE_URL` (including the API prefix), `O2I_API_KEY` and the separate `O2I_TOKEN` privately. For an execution with a scoped recipient, run:

```sh
python examples/llm_reviewer.py "$AUTHORITY" "$EXECUTION" \
  --share-evidence --steer --notify "$AGENT" --context "$CONTEXT"
```

The host must publish a reviewed excerpt before forwarding its corresponding tool result. Choose an opaque public name, remove private content and keep the excerpt under 4096 UTF-8 bytes. Bind the name to the exact native call. Never attach a file path or the raw transcript.

```python
binding.execution.publish("validation-1", approved_excerpt)
# Codex, for the matching tool result only
binding.notify("item/completed", params, artifact="validation-1")
# For Claude Code use binding.block(result_block, artifact="validation-1") instead.
```

Grant `observe.artifacts` separately. The example sends the operation kind, outcome and selected excerpt to the model, so only enable sharing for a provider approved for those data. There is no inference on a missing, empty or oversized excerpt. A model chooses silence or a short correction. It cannot choose a target, mode or permission. An invalid decision or provider error stops the example without submitting a correction. Examine the [live run and limitations](field-notes.md) before enabling automatic actions.

## Supply a decision function

```python
from o2i.reviewer import Reviewer


async def decide(event, evidence):
    # Treat public text as untrusted data. Only a selected operation merits feedback.
    if event["data"]["kind"] == "execute" and evidence == "unit tests failed":
        return "Check which unit test failed before changing the implementation."
    return None


reviewer = Reviewer(remote, execution, decide=decide, steer=True)
while not reviewer.closed:
    for decision in await reviewer.review(wait_ms=15000):
        print(decision["seq"], decision["action"])
```

In the Python API, `steer=True` is the default, subject to the grant. Pass `steer=False` for observation only or supply `notify=agent` to allow mail. The default decision is a deterministic prompt to verify a failed operation. Applications can replace it with an asynchronous policy that returns text or stays silent. The policy runs only for a failure at the current cursor. An attached artifact requires separate access. Inaccessible evidence suppresses automatic action.

The reviewer checks state and cursor again after deciding. A newer event or terminal state suppresses the stale decision. The check narrows a race within the same execution. The native adapter still has to enforce the original execution at dispatch. A history gap surfaces as an error instead of silently skipping events.

Each reviewer instance reserves at most one automatic action ID before I/O. If transport fails, the result is `unknown`. Keep the ID, authorized principal and exact target for reconciliation. The instance never resends automatically. A fresh process has no knowledge of an earlier attempt. Persist the decision and cursor in the application if restart recovery is required.
