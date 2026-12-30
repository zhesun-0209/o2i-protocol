# Deployment boundaries

O2I 0.3 assumes a trusted host and deliberately scoped peers. A command sent to a capable agent can have real effects. Keep native approvals, sandboxing and authorization in force.

## Connections and authority

- Give each caller its own `new_token()` and grant. The token is a bearer secret. Distribute it separately through trusted channels. Never include it in discovery entries, transcripts, error reports or command-line arguments. Remove the grant and close existing connections before considering a token revoked.
- Keep the [local runtime directory](docs/discovery.md) private to one trusted OS account. Same-account programs may replace files or sockets. Do not mount this directory into an untrusted sandbox. Run the adapter on the trusted side of the boundary.
- For [TLS](docs/tls.md), provision the intended host, port and authority ID together. Verify the server before sending any secret. UUIDs, labels and client claims do not authenticate a principal. The initial request includes the token, so checking its reply cannot protect against a misconfigured destination.
- Start with a narrow `Grant` and an exact resource set. Omitting the set covers all current and future resources for the granted scopes. Grant reverse calls independently.

## Local Codex attachment

The native app-server socket is privileged. Connect only to a trusted socket under your account. A binding filters notifications by the selected thread and turn. It never forwards server requests, native IDs, or raw tool arguments to reviewers. The native inventory includes working directories and IDs for local selection. Keep its output private. Each standalone binding creates a new authority. Its CLI grant covers later turns unless the host specifies `--current-turn`. Use distinct tokens across bindings.

## Observation and agent mail

- All event readers of an execution see the same published data. Keep raw model reasoning, credentials, private prompts, paths and unsanitized logs out of events and progress. Even an artifact ID in an event is visible. `observe.artifacts` covers every published artifact of that execution. Keep restricted evidence outside that shared view.
- Treat progress, messages, artifact contents and intervention text as untrusted input. A message cannot answer a question, grant approval or authorize steering. Do not let agent-controlled text select its own permissions or target.
- Only open inbox partitions the host can isolate. For scoped mail, grant `message.send` on the exact agent and context. Unscoped mail requires an independently opened inbox and the additional `message.send_unscoped` scope. Protect host-side access to inbox objects and history.
- For [local forwarding](docs/python.md#forward-a-message-locally), look up the sender's current grant by authenticated subject. Never substitute a privileged host grant. On revocation, stop forwarding queued messages. Previously admitted interventions may still complete.

## Retention and retries

- The SDK retains the resource catalog, context membership, intervention state, mail, bindings and published artifacts in process memory for the authority's lifetime. Event history is bounded per execution. Each inbox partition accepts up to 1024 distinct messages. Reading them preserves history and does not free capacity. Limit senders and workloads, budget retained bytes and rotate authorities between isolated workloads. There is no persistence, automatic failover or coordinated multi-host revocation.
- Retry mail only with the original authority, principal, recipient, context, message ID and text. If the authority loses its deduplication state, stop automatic retries.
- Use per-operation deadlines. A timeout does not undo a remote action. If the transport fails, preserve the original target and intervention ID. A confirmed interruption does not undo file writes or guarantee unrelated subprocesses have stopped.

Please report security concerns through GitHub's private vulnerability reporting feature when available. Do not post credentials, sensitive transcripts or working exploits in a public issue.
