# Finding a local authority

Two independently started adapters need a shared way to find a connection. On a
Unix host, the O2I Python SDK can use a private directory shared by processes
running under one user account. Each publisher writes one record. Either side
can start first. No background registry or network broadcast is required.

## Find a candidate

The default directory is `$XDG_RUNTIME_DIR/o2i` when
[`XDG_RUNTIME_DIR`](https://specifications.freedesktop.org/basedir/latest/)
is set, otherwise `/tmp/o2i-<effective-uid>`. Both parties can also specify the
same short, absolute path. On macOS, keep the directory path under 72 bytes
to leave room for the socket name.

```python
from o2i.discovery import LocalDirectory

directory = LocalDirectory()
for candidate in directory.discover():
    print(candidate.authority, candidate.label, candidate.path)
```

When an application already knows the intended authority ID, it can call
`directory.resolve(authority_id)` for an immediate lookup or
`await directory.wait_for(authority_id, timeout=5)` to wait for a publisher.
Only the latter polls. An immediate miss raises `LookupError` and a missed
deadline raises `TimeoutError`.

A label is a display hint. Two publishers can have the same label. Select an
authority by its full ID. When a directory listing would reveal too much, use a pinned authority ID
with `connect_local` or configure a [direct TLS endpoint](tls.md).

## Publish a candidate

The local directory format is a convention for Unix sockets in v0.2. Other
transports can use their own discovery mechanisms.

1. Choose a private directory owned by the effective user, mode `0700`. Its
   parent must already exist. The SDK can create the final directory.
2. Call `directory.socket_path(authority_id)`. Bind and listen there, then
   set the socket to mode `0600`. A failed bind must leave the existing
   socket alone.
3. Call `directory.publish(authority_id, label="reviewer")`. The SDK writes
   a private file and atomically renames it to `<authority-id>.json`.
4. On shutdown, use the same directory object to call
   `directory.withdraw(authority_id)`. The listener is responsible for closing
   and removing its socket.

For independent implementations, encode the authority's 16 UUID bytes in
network byte order as lowercase, unpadded Base32 and append `.sock`.
The directory entry uses the canonical lowercase UUID in its filename.
For example, the following record maps to
`aaaaaaaaabaabaaaaaaaaaaaaa.sock` in the same directory.

```json
{
  "version": "0.2",
  "authority": "00000000-0000-4000-8000-000000000000",
  "pid": 1234,
  "label": "reviewer"
}
```

Records are UTF-8 JSON objects of at most 4096 bytes with mode `0600`.
The PID identifies the publishing process on this host.
`label` can be omitted, null or a printable string of 1–120 characters.
The reader always derives the endpoint from the UUID. Paths and URLs in
record fields are ignored.

## Trust and stale records

- Discovery provides **unverified candidates**. Establish the peer's identity
  through the configured transport and trust policy. Check that the connected
  authority matches the expected ID before sending requests. Check
  permissions separately for every protected resource and action.
- Directory permissions isolate OS accounts. A process with the same user
  privileges can replace a record or socket. Do not share this directory with
  untrusted processes or mount it into an agent sandbox. Keep credentials,
  execution history and private instructions out of records.
- Readers ignore malformed entries, missing sockets, unsafe file types or
  modes, and dead publisher PIDs. A process can exit after lookup, and PIDs
  can be reused. Treat connection failure as a failed candidate. Never retry
  an intervention against a different authority or execution.
- Readers leave stale files in place. The owner may remove a stale socket
  after confirming its listener has stopped. A fresh authority ID avoids
  inheriting stale references when no prior state can be recovered.
