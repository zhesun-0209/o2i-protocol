# Attach a reviewer to a running Codex session

Keep working in the original terminal. A second local client can subscribe to one loaded Codex thread. An authorized reviewer can follow that session across turns. Every correction still names one execution.

```mermaid
flowchart LR
    T[Original terminal] <--> D[Codex app-server]
    D <--> B[Codex binding]
    B <--> S[Local O2I authority]
    S <-->|Scoped access| R[Reviewer]
    B --> C[Context for one thread]
    C --> E1[Turn 1]
    C --> E2[Turn 2]
    R -.->|Advice about turn 1| E1
```

## Start with observation

Use Python 3.11+ on macOS or Linux. From the checkout containing this guide, install the optional Unix WebSocket client. Keep the O2I environment separate from the agent's shell.

```sh
python -m pip install '.[codex]'
o2i sessions
```

The inventory queries the local [Codex daemon](https://developers.openai.com/codex/cli/reference/) for loaded, non-ephemeral threads. The result includes native thread IDs, working directories and status. Keep it local. A saved conversation or a PID alone cannot establish a live connection. For an explicitly managed [app-server](https://learn.chatgpt.com/docs/app-server), pass the same trusted absolute `--socket PATH` to both commands. An isolated `codex --no-daemon` terminal need not expose a socket.

Choose the exact ID of a session under your control. If the thread has no saved first turn yet, send its first prompt in the original terminal before attaching.

In the host shell, provision a fresh token and run the foreground server.

```sh
export O2I_TOKEN="$(python -c 'import o2i; print(o2i.new_token())')"
o2i attach codex --thread "$THREAD"
```

Provide the same token to the reviewer via a trusted channel. Keep it out of arguments, discovery files and logs. The host prints one JSON record containing `authority`, `agent`, `context`, `execution` and `scopes`. The execution can be null while idle. Pass the public authority and context IDs from this record to the reviewer.

```sh
o2i review "$AUTHORITY" --follow "$CONTEXT" --retries 2
```

The reviewer waits through idle periods and reports operations that failed or were denied. It tracks a fresh execution reference for each turn. A host can instead include only the active turn with `--current-turn`. That option refuses an idle thread or a turn change during setup. Use `o2i review "$AUTHORITY" "$EXECUTION"` to watch just one execution.

Ctrl-C or SIGTERM in the **host** shell detaches the binding. The original client keeps its thread. Closing a reviewer disconnects only that peer. `o2i serve codex --thread "$THREAD"` is equivalent to `attach`. `o2i discover` lists O2I publishers separately from the native session inventory.

## Decide what a peer can do

| Host option | Peer operation | Scope |
| --- | --- | --- |
| Default | Status, events, discovery, context follow | This binding, including future turns |
| `--current-turn` | Same operations | Only the turn pinned at attach |
| `--show-mail` | `send_message(agent, ..., context=context)` | The host prints private notes as JSON. No input goes to Codex. |
| `--allow-steer` | `steer(execution, text)` | One named execution per call |
| `--allow-interrupt` | `interrupt(execution)` | One named execution per call |

Opt-ins cover every included turn. Pair them with `--current-turn` to exclude successors. The CLI token represents one principal. Use the SDK with distinct tokens to give peers different grants. Native approvals and user questions stay with the original client. Never share the native socket with the reviewer.

To try a correction on a disposable task, add `--allow-steer` to the host and `--steer` to the reviewer. The [reference policy](reviewer.md) takes at most one automatic action per execution. It skips a superseded failure and never steers to bypass a denial. The follow command prints the initial submission receipt and includes the settled receipt in the closing row. An acknowledgement alone cannot establish delivery. Attach has no access to upstream model inputs.

For a private note, enable `--show-mail` and pass `--notify "$AGENT"` to the following reviewer. Use a private terminal. Never pipe this output into a public log. The SDK offers explicit nonblocking requests through `session.turn.invite` on a controlled binding. Answering consumes one invitation and stays bound to that execution. A note opens no request.

## Choose the lifetime of the native connection

| API | What it owns | On exit |
| --- | --- | --- |
| `async with Codex.attach(thread_id) as session` | A new client connection to the existing app-server | Unsubscribe and close that connection |
| `Codex.bind(thread_id, turn_id=..., rpc=...)` | An O2I binding fed by your existing reader | Call `session.detach()` and keep your native client |
| `async with Codex.launch(cwd=...) as session` | A private app-server child and ephemeral read-only thread | Close that child only |

Attach and launch default to observation. Use `control=True` to connect native controls, then grant each required operation. For a borrowed client, omit `rpc` for observation or supply its async call function for control. Forward native notifications to `session.notify(method, params)`. A published artifact can be associated with a matching completion via the optional `artifact` argument. The original application remains the only event reader and approval responder.

The following host allows two peers to follow the same session. Only the second can steer. To serve several sessions in a process, run one such coroutine per thread with distinct tokens. Each binding has its own authority, context, inbox, event cursors and control handles.

```python
from o2i import Grant
from o2i.codex import Codex


async def publish(thread_id, reader_token, reviewer_token):
    if reader_token == reviewer_token:
        raise ValueError("Use distinct credentials")
    read = {"discover", "context.follow", "observe.status", "observe.events"}
    async with Codex.attach(thread_id, control=True) as session:
        grants = {
            reader_token: Grant(read),
            reviewer_token: Grant(read | {"intervene.steer"}),
        }
        await session.serve(grants)
```

For a new private child the local owner can call `await session.start(prompt)`. The CLI equivalent is `o2i serve codex --launch-file PROMPT_FILE`. This starts a real turn using the local Codex configuration and can incur model charges. The child uses `sandbox=read-only` and `approvalPolicy=never`. A remote O2I peer cannot launch a task.

## Failure and recovery

- **Joining in progress.** The client checks the loaded inventory, reads metadata, subscribes with `thread/resume` and reconciles buffered notifications with the active turn snapshot. Only observed events are published. Codex exposes separate inventory and resume calls. A concurrent unload can race that check.
- **Stale advice.** Every steer sends the captured `expectedTurnId`. The adapter correlates native echoes with a fresh client message ID. Interruption uses the captured thread and turn IDs. Neither operation starts a successor.
- **Peer connection loss.** The CLI can reconnect to the same authority with `--retries N`. It retains the event cursor and action ID in memory. It never resends native input on uncertainty. After restarting the CLI, `--after` is the number of finished executions with `--follow` or the last processed sequence for one execution. Check an uncertain receipt before restarting automatic actions.
- **Native connection loss.** The server revokes input, stops publication and withdraws its descriptor. A lost connection cannot prove completion. Recheck the thread and explicitly attach again with a fresh token. A new authority never inherits old targets or replays pending advice.
- **Shutdown.** Already dispatched actions may still take effect. SIGKILL can leave a stale descriptor and socket. [Local discovery](discovery.md) ignores entries without a live publisher. Keep the directory and the native socket within a trusted account.

## Reproduce the checks

```sh
python -m pip install '.[codex,test]'
O2I_TEST_CODEX=1 python -m pytest -q tests/test_codex_session.py tests/test_codex_live.py
```

The [live test](../tests/test_codex_live.py) uses a real app-server and a loopback response fixture. An original client owns two threads before a standalone host and a separate reviewer join. Assertions cover a failed command, one same-turn correction, mail isolation, late rejection, an interrupt, reconnection and a subsequent turn after detach. The [session tests](../tests/test_codex_session.py) cover concurrent authorities and native loss. See [deployment boundaries](../SECURITY.md) before enabling input.
