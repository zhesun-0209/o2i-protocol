"""Explicit trust bindings for local or TLS streams. No background registry."""

from __future__ import annotations

import asyncio
import re
import secrets
import socket
import ssl
from collections.abc import Mapping
from contextlib import asynccontextmanager

from .client import Remote
from .discovery import LocalDirectory
from .model import VERSION, Grant, authority_id, keys
from .protocol import dispatch
from .runtime import DENIED, Authority
from .wire import MAX_FRAME_BYTES, Peer, RpcError


def new_token() -> str:
    """Share out of band with one caller. Never put this in discovery metadata."""
    return secrets.token_urlsafe(32)


def _valid(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", value))


class Listener:
    def __init__(self, authority: Authority, grants: Mapping[str, Grant]):
        self.authority = authority
        if not grants or any(not _valid(k) or not isinstance(v, Grant) for k, v in grants.items()):
            raise ValueError("Provide a token-to-Grant mapping. Use new_token() for each client.")
        self._grants = dict(grants)
        self._tasks: set[asyncio.Task] = set()
        self.links: set[Remote] = set()
        self.connected = asyncio.Event()
        self._stopping = False
        self.port: int | None = None

    def accept(self, reader, writer):
        if self._stopping or len(self._tasks) >= 128:
            writer.close()
            return
        task = asyncio.create_task(self._serve(reader, writer))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _serve(self, reader, writer):
        grant = None
        link = None
        attempted = False

        async def handle(method, p):
            nonlocal grant, link, attempted
            if grant is not None:
                if method == "hello":
                    raise RpcError(-32000, "Already initialized")
                return await dispatch(self.authority, grant, method, p)
            if method != "hello" or attempted:
                raise RpcError(-32000, "Initialization required")
            attempted = True
            try:
                keys(p, "version authority target token")
                authority_id(p["authority"])
                if p["version"] != VERSION or p["target"] != self.authority.id:
                    raise RpcError(-32000, "Version or authority mismatch")
                if not _valid(p["token"]):
                    raise ValueError
            except ValueError:
                raise RpcError(-32602, "Invalid hello") from None
            # The token selects a locally configured subject. A peer's asserted
            # authority is a routing hint and never selects its privileges.
            grant = next(
                (g for t, g in self._grants.items() if secrets.compare_digest(t, p["token"])), None
            )
            if grant is None:
                raise RpcError(DENIED, "Access denied or resource unavailable")
            link = Remote(peer, p["authority"], subject=grant.subject)
            self.links.add(link)
            self.connected.set()
            return {"authority": self.authority.id, "version": VERSION}

        peer = Peer(reader, writer, handle, allow_notifications=False)
        peer.start()
        try:

            async def expire():
                await asyncio.sleep(5)
                if grant is None:
                    await peer.close()

            timer = asyncio.create_task(expire())
            try:
                await peer.wait_closed()
            finally:
                timer.cancel()
                await asyncio.gather(timer, return_exceptions=True)
        finally:
            if link is not None:
                self.links.discard(link)
                if not self.links:
                    self.connected.clear()
            await peer.close()

    async def stop(self):
        self._stopping = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


@asynccontextmanager
async def serve_local(
    authority: Authority,
    grants: Mapping[str, Grant],
    *,
    directory: LocalDirectory | None = None,
    label: str | None = None,
):
    """Publish only local, unprivileged descriptors and leave existing sockets intact."""
    listener = Listener(authority, grants)
    directory = directory or LocalDirectory()
    path = directory.socket_path(authority.id)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    inode = None
    try:
        sock.bind(str(path))
        inode = path.lstat().st_ino
        path.chmod(0o600)
        server = await asyncio.start_unix_server(listener.accept, sock=sock, limit=MAX_FRAME_BYTES)
        async with server:
            directory.publish(authority.id, label=label)
            try:
                yield listener
            finally:
                directory.withdraw(authority.id)
                await listener.stop()
    finally:
        sock.close()
        if inode is not None:
            try:
                if inode == path.lstat().st_ino:
                    path.unlink()
            except FileNotFoundError:
                pass


@asynccontextmanager
async def serve_tls(
    authority: Authority, grants: Mapping[str, Grant], host: str, port: int, *, tls: ssl.SSLContext
):
    """Serve an explicitly configured TLS endpoint without advertising it."""
    if not isinstance(tls, ssl.SSLContext):
        raise TypeError("A server TLS context is required")
    listener = Listener(authority, grants)
    server = await asyncio.start_server(
        listener.accept, host, port, ssl=tls, ssl_handshake_timeout=5, limit=MAX_FRAME_BYTES
    )
    async with server:
        listener.port = server.sockets[0].getsockname()[1]
        try:
            yield listener
        finally:
            await listener.stop()


@asynccontextmanager
async def _connected(local, target, token, reverse, reader, writer):
    ready = asyncio.Event()

    async def handle(method, params):
        await ready.wait()
        return await dispatch(local, reverse, method, params)

    peer = Peer(reader, writer, handle, allow_notifications=False)
    peer.start()
    try:
        if not _valid(token):
            raise ValueError("Invalid token format")
        reply = await peer.call(
            "hello",
            {"version": VERSION, "authority": local.id, "target": target, "token": token},
            timeout=5,
        )
        if reply != {"version": VERSION, "authority": target}:
            raise RpcError(-32000, "Version or authority mismatch")
        ready.set()
        yield Remote(peer, target)
    finally:
        await peer.close()


@asynccontextmanager
async def connect_local(
    local: Authority,
    target: str,
    token: str,
    *,
    directory: LocalDirectory | None = None,
    reverse: Grant | None = None,
    timeout: float = 5,
):
    """Resolve a pinned authority within the same trusted OS account."""
    directory = directory or LocalDirectory()
    entry = await directory.wait_for(target, timeout=timeout)
    async with asyncio.timeout(timeout):
        reader, writer = await asyncio.open_unix_connection(entry.path, limit=MAX_FRAME_BYTES)
    async with _connected(local, target, token, reverse or Grant(), reader, writer) as remote:
        yield remote


@asynccontextmanager
async def connect_tls(
    local: Authority,
    target: str,
    token: str,
    host: str,
    port: int,
    *,
    tls: ssl.SSLContext | None = None,
    reverse: Grant | None = None,
):
    """Use an explicitly trusted host. Never follow an unauthenticated network hint."""
    authority_id(target)
    tls = tls or ssl.create_default_context()
    if tls.verify_mode != ssl.CERT_REQUIRED or not tls.check_hostname:
        raise ValueError("TLS certificate and hostname verification are required")
    async with asyncio.timeout(10):
        reader, writer = await asyncio.open_connection(
            host, port, ssl=tls, server_hostname=host, limit=MAX_FRAME_BYTES
        )
    async with _connected(local, target, token, reverse or Grant(), reader, writer) as remote:
        yield remote
