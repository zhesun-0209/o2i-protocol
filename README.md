# O2I · Observation-to-Intervention Protocol

O2I lets authorized participants observe an agent as it works and intervene while the work is still in progress, even when the participants use different agent harnesses.

**Status** — Early design draft. This repository describes the intended scope. The wire format and SDK are still open for discussion.

## Protocol core

An **execution** is a unit of work with its own identity and lifecycle. A harness might expose a turn or a run as an execution. A participant can attach to an existing execution even if someone else started it.

- **Observation** lets a participant inspect the execution's state and follow events as work progresses.
- **Intervention** lets a participant request a change to that execution, such as steering ongoing work or interrupting it. Acknowledging receipt of a request and reporting its effect are separate events.

The two capabilities can be granted independently. An observer can remain read-only, and an authorized participant can intervene without first subscribing to events.

O2I leaves roles and deployment topology to the application. It does not require a central coordinator.

## SDK boundary

An SDK can offer helpers to start work, attach to the resulting execution, and wait for completion. The protocol core also supports participants that join work already in progress and have no permission to start new work.
