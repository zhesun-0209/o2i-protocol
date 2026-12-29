# LangGraph and LangSmith Agent Server

One O2I Execution covers one invocation of a compiled graph or one Agent Server run. Parallel nodes are operations within that execution. A later run can share the thread and O2I context. Give it a fresh binding and execution reference.

## Local graph

Use a checkpointer and [v2 task streaming](https://docs.langchain.com/oss/python/langgraph/streaming#tasks). The host owns the invocation and reports its outcome. This binding exposes observations only.

```python
from uuid import uuid4

from o2i.adapters.langgraph import LangGraphRun


async def invoke(owner, graph, value, thread_id, expose):
    run_id = uuid4()
    config = {"run_id": run_id, "configurable": {"thread_id": thread_id}}
    run = LangGraphRun(owner, run_id=str(run_id), thread_id=thread_id)
    expose(run.execution.ref)
    try:
        async for part in graph.astream(value, config, stream_mode="tasks", version="v2"):
            run.observe(part)
    except Exception:
        run.execution.finish("failed")
        raise
    run.execution.finish()
```

Supply a dedicated stream for each binding. Task frames often omit the run ID. The host keeps the graph state, node names, IDs, inputs, outputs and exception details private.

| Native evidence | O2I observation |
| --- | --- |
| Task scheduled | `operation.requested` with kind `other`. On resume, a scheduled node may reuse a saved result. |
| Task result with no pending interrupts | `operation.ended` with `succeeded` or `failed` according to the error field. A late subscriber may see only the result. |
| [Graph interrupt](https://docs.langchain.com/oss/python/langgraph/interrupts) waiting for input | Leave the operation unresolved. The invocation can return normally at this checkpoint. Bind a new execution for `Command(resume=...)`. |

The binding correlates task IDs within each subgraph namespace. Replayed frames keep the same opaque operation ID. An authorized [Reviewer](reviewer.md) can observe a failure and send mail to a scoped inbox while the execution is active. The receiving host decides when to read it. The Reviewer skips an automatic action if the execution has already ended.

## Agent Server

Use the thread and run IDs returned by the server. To enable targeted cancellation, pass the async [cancel method](https://docs.langchain.com/langsmith/agent-server-api/thread-runs/cancel-run) and grant `intervene.interrupt` separately. Omit the callback for read-only access. Starting a new run via [double texting](https://docs.langchain.com/langsmith/double-texting) never implements `steer`.

```python
run = LangGraphRun(owner, thread_id=thread_id, run_id=run_id, cancel=client.runs.cancel)
expose(run.execution.ref)
async for part in client.runs.join_stream(thread_id, run_id, stream_mode="tasks"):
    run.observe(part)
if run.execution.state == "active":
    run.status(await client.runs.get(thread_id, run_id))
```

A successful cancel RPC acknowledges the request. Only a matching [terminal run status](https://docs.langchain.com/langsmith/agent-server-api/thread-runs/join-run-stream) of `interrupted` confirms cancellation. A normal `success` closes the execution as completed, including a stop for graph input. `error` and `timeout` close it as failed. A gap emits `langgraph.gap` without native details. If the stream disconnects, rejoin or query that exact run until its outcome is known. Never apply the status of the latest run on the thread.

## Reproduce locally

Verified on Python 3.13.12 with LangGraph 1.3.6 and langgraph-sdk 0.4.17. Run from the repository root in a fresh environment.

```sh
python -m pip install -e '.[test]' 'langgraph==1.3.6' 'langgraph-sdk==0.4.17'
LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false python -m pytest -q tests/test_langgraph*.py
```

The integration tests run a real parallel graph with one failing node, a checkpoint and resume, and an SDK cancel request plus event stream over simulated HTTP. They require no model keys or online services. Live Agent Server cancellation remains unverified.
