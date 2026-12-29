# Changelog

## 0.3.0

Wire version `0.3` requires a coordinated upgrade. Both peers check the exact version during discovery and initialization. A 0.2 application should stay on its matching SDK until both ends are ready.

- [Observation](spec/README.md#42-observation-families) adds optional operation stages, public progress and a cursor-consistent snapshot. Declare observation families before publication. Move custom events out of the reserved `operation.` and `progress.` prefixes.
- [Agent mail](spec/README.md#62-agent-messages) adds one method, `messages.send`. The default host receives nothing until an inbox is opened and the sender is granted access. Reading and forwarding remain local.
- [Questions and approvals](spec/README.md#61-requests-and-responses) support bounded waits and pagination. Existing answers remain tied to their original execution.
- [Reviewer](docs/reviewer.md) adds a reference policy and local CLI. Codex and Claude adapters expose correlated operations without forwarding command contents. Only a verified native target supports steering.
- The [0.2 journal](website/README.md) remains a reproducible historical snapshot.

## 0.2.0

Execution-bound nonblocking input, one authorized response and separate delivery evidence. See the [0.2 specification](https://github.com/zhesun-0209/o2i-protocol/blob/v0.2.0/spec/README.md).
