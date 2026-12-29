# OpenAI Agents SDK for Python

One O2I Execution covers one [streamed run](https://openai.github.io/openai-agents-python/streaming/), including its model calls, tools and handoffs. Two concurrent runs can share an O2I agent and context. Each has a distinct execution reference, native result and [input queue](https://openai.github.io/openai-agents-python/ref/run_config/).

```python
from contextlib import aclosing

from agents import RunConfig
from o2i.adapters.agents import AgentsRun


async def serve(owner, agent, prompt, expose):
    run = AgentsRun(owner, agent, prompt, run_config=RunConfig(tracing_disabled=True))
    async with aclosing(run.stream_events()) as events:
        expose(run.execution.ref)  # Give an authorized reviewer the target reference.
        async for event in events:
            pass  # Handle native events privately on the host.
    return run.result
```

Start the run on the authority's event loop. Drain `run.stream_events()` once, including after an interrupt. The adapter needs this stream to publish operations and close the execution. A reviewer can use `Reviewer(remote, ref)` concurrently. Grant observation and steering separately.

## Evidence and limits

| Native signal | What a peer can conclude |
| --- | --- |
| `tool_called` and `tool_output` with call IDs | A request and result share an opaque operation ID. The kind is `other`. Native IDs, prompts and tool content stay on the host. |
| `RunInputQueue.steer(text)` returns | The targeted queue acknowledged the input. The SDK can retry an in-flight model call or defer input. It supplies no per-message consumption receipt, so unresolved delivery closes as `unknown`. |
| `RunResultStreaming.cancel()` returns | Cancellation was requested. Only a cancelled native run-loop task confirms `interrupted`. External tool side effects may persist. |
| Run returns for approval | This invocation completed. The host handles `result.interruptions` and starts a fresh execution on resume. Pending queue entries stay behind. |

By default, an output has outcome `unknown`. To trigger the example Reviewer on failure, attach a trusted classification to a function tool. Here the tool returns a numeric exit status.

```python
from agents import function_tool


@function_tool(
    custom_data_extractor=lambda ctx: {"o2i_outcome": "succeeded" if ctx.output == 0 else "failed"}
)
def check() -> int:
    return 9
```

Compute this field from a trusted result. Copying model or tool text into it would allow untrusted content to trigger a review. Supported values are `succeeded`, `failed`, `denied` and `cancelled`.

## Reproduce locally

Use a fresh environment in the repository root. The tests run the native SDK with an in-process `ScriptedModel`. They inspect model inputs independently of O2I receipts and require no API key.

```sh
python -m pip install -e '.[test]' 'openai-agents==0.30.0' 'openai==3.76.1'
OPENAI_AGENTS_DISABLE_TRACING=1 python -m pytest -q tests/test_agents.py
```
