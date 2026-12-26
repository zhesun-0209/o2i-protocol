# Deployment boundaries

O2I 0.1 is an early reference protocol. Use it with a trusted host and deliberately scoped peers. A command sent to a capable agent can have real effects. Keep native approvals, sandboxing and authorization in force.

- Give each caller its own `new_token()` and grant. The token is a bearer secret. Distribute it separately through trusted channels. Never include it in discovery entries, transcripts, error reports or command-line arguments. Remove the grant and close existing connections before considering a token revoked.
- Keep the [local runtime directory](docs/discovery.md) private to one trusted OS account. Same-account programs may replace files or sockets. Do not mount this directory into an untrusted sandbox. Run the adapter on the trusted side of the boundary.
- For [TLS](docs/tls.md), provision the intended host, port and authority ID together. Verify the server before sending any secret. UUIDs, labels and client claims do not authenticate a principal. The initial request includes the token, so checking its reply cannot protect against a misconfigured destination.
- Start with a narrow `Grant` and an exact resource set. Omitting the set covers all current and future resources for the granted scopes. Grant reverse calls independently. Do not expose raw model reasoning, secrets, prompts, paths or unsanitized logs via events. Treat artifact contents and intervention text as untrusted input.
- The SDK retains the resource catalog, context membership, intervention state, text and published artifacts in process memory for the authority's lifetime. It bounds event history per execution. Rotate authorities between isolated workloads and enforce application-level budgets for concurrent executions and retained bytes. There is no persistence, automatic failover or coordinated multi-host revocation.
- Use per-operation deadlines. A timeout does not undo a remote action. If the transport fails, preserve the original target and intervention ID. A confirmed interruption does not undo file writes or guarantee unrelated subprocesses have stopped.

Please report security concerns through GitHub's private vulnerability reporting feature when available. Do not post credentials, sensitive transcripts or working exploits in a public issue.
