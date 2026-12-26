# Connecting to a known TLS endpoint

One authority listens. Its peer opens one verified TLS connection. Either side
can make calls on that connection, subject to independent grants. The listener
does not advertise a network address or require a registry.

## Configure the listener

This example binds only to loopback. The certificate must include the IP address
`127.0.0.1` as a subject alternative name. For a remote deployment choose the
intended interface and a certificate matching the host that clients will dial.

```python
import ssl
from o2i import Authority, Grant, new_token, serve_tls


async def listen(server: Authority, token: str, stop):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain("server-chain.pem", "server-key.pem")
    grants = {token: Grant({"discover"})}
    async with serve_tls(server, grants, "127.0.0.1", 8443, tls=tls):
        await stop.wait()
```

Generate a distinct credential per caller with `new_token()`. Provision the
server's `server.id`, host and port through trusted configuration. Deliver
the credential separately via a secret store. Keep tokens and private keys
out of discovery, logs and source control.

## Connect from the other process

```python
import ssl
from o2i import Authority, connect_tls


async def inspect(server_id: str, token: str):
    tls = ssl.create_default_context(cafile="trusted-ca.pem")
    async with connect_tls(Authority(), server_id, token, "127.0.0.1", 8443, tls=tls) as remote:
        return await remote.resources("execution")
```

Omit `tls` to use the system trust store. The client requires both certificate
and hostname verification, as described in [Python's TLS documentation](https://docs.python.org/3/library/ssl.html#client-side-operation).

## Trust boundary

TLS authenticates the configured host before the caller sends its token.
The initial `hello` carries the expected authority ID **and** the token.
An authority mismatch rejects the session, but the endpoint has already
received the token. Only connect to an endpoint trusted to receive it.

The listener maps the token to a local grant. A caller's self-reported
authority ID is a routing hint. It confers no privileges. Reverse operations
are denied by default. Enable only the required scopes and exact resource
references with `reverse=Grant(...)` on `connect_tls`.
