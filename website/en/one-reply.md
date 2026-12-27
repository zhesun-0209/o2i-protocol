# Permission to answer once

A writer asks which format to use and continues checking sources. How can a reviewer answer that one question while the writer keeps control of the work?

## Who initiates input?

O2I 0.2 supports nonblocking invitations. The owner opens a request for one recipient on a particular execution. That peer can respond once with `respond.input` and the request ID. Unsolicited guidance requires a separate `intervene.steer` grant.

```python
from o2i import Authority, Grant

owner = Authority()
work = owner.start()
reader = Grant({"respond.input"}, resources={work.ref})


async def on_answer(execution, key, mode, text):
    execution.emit("format_selected", {"format": text})
    execution.report(key, "delivered")


request_id = work.invite(
    "Plain text or HTML?",
    recipient=reader.subject,
    handler=on_answer,
)
work.emit("progress", {"step": "checking sources"})
```

This minimal handler consumes the format choice as an application event. A native model adapter must wait for confirmed input on the target execution before reporting `delivered`.

## What happens to the second reply?

The recipient finds the invitation with `requests.list` and answers through `requests.respond`. The first valid response consumes it. Duplicates and cross-turn attempts fail. A responder that lost the result can query `requests.receipt`.

Consuming an invitation and delivering the input happen at distinct points. The execution may finish after admission but before dispatch. The reply can close as `stale` without carrying into the next turn.

## What still waits?

A protected operation waits for approval. A native tool that depends on a choice retains its own request and waiting behavior. Other observation and communication can proceed independently.

The protocol limits who can answer, how many times and where the answer goes. The application or reviewer still needs to decide whether an answer stays within the question's scope.

## Verify across languages

Install the test dependencies in the [source snapshot](source.md) with Node.js 22 or newer available. A Python publisher and an independent Node peer exercise both steering and a one-shot response.

```sh
python -m pytest -q tests/test_node.py
```

[Publisher](../../examples/publisher.py) · [Independent Node.js peer](../../examples/peer.mjs)
