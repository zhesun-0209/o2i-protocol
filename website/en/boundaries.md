# What does a stop button target?

A button says “Stop.” Its implementation still needs an owner, a boundary and evidence of completion. The same interaction leads to different identifiers across four interfaces.

## Choose the object first

**A delegated task.** The [A2A Cancel Task specification](https://a2a-protocol.org/latest/specification/) lets a client request cancellation of ongoing work. The task may have completed already or reached a stage where cancellation is unavailable. If a delegation spans several native turns, establish whether the entire task is the intended target.

**An editor prompt turn.** The [ACP prompt-turn contract](https://agentclientprotocol.com/protocol/prompt-turn) describes a `session/cancel` notification and the cancelled response to the original `session/prompt`. A bridge needs to preserve that association.

**A shared session.** The [AHP introduction](https://microsoft.github.io/agent-host-protocol/guide/what-is-ahp.html) starts with multiple clients sharing a synchronized view of a server session. When one client acts, peers need to observe authoritative state changes. Consider subscriptions and state synchronization alongside controls.

**One running execution.** An O2I participant can join partway through. A peer with an exact reference and permission to interrupt that execution can request a stop and inspect its receipt, even without session ownership or discovery rights over other work.

## Draw the boundary in a real workflow

Suppose a delegated task takes two turns. A reviewer spots an error in the first while the second is already running. The application wants the delegation to continue. An operation addressed to the predecessor should expire and the successor should keep running.

If the user intends to abandon the whole task, the application also has to stop future scheduling, reconcile outstanding work and decide what to retain. One execution-level interrupt cannot express all of those decisions.

## Three integration checks

1. Record the upstream task ID, native session ID, native turn ID and O2I reference separately. State what lifetime each identifies.
2. Keep the binding through the point of effect. A native “stop current” interface needs an exclusivity guarantee to support the mapping.
3. Check terminal state. Distinguish request acknowledgment, execution termination and external process exit.

This is a design comparison by control boundary. Each protocol retains its own transport and authorization contract. Direct interoperability would require a separate binding. [Reproduce a rollover](late-interrupt.md)
