"""TLS and hello checks use only loopback and test-only credentials."""

import asyncio
import json
import shutil
import ssl
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from o2i import VERSION, Authority, Grant, RpcError, connect_tls, new_token, serve_tls
from o2i.runtime import DENIED
from o2i.wire import MAX_FRAME_BYTES, Peer

HOST = "127.0.0.1"


def _contexts(ip):
    """Load a one-day leaf into memory, then remove all certificate files."""
    executable = shutil.which("openssl")
    if not executable:
        pytest.skip("TLS integration tests need the openssl CLI")
    with TemporaryDirectory() as path:
        directory = Path(path)
        cert, key = directory / "leaf.pem", directory / "key.pem"
        config = directory / "req.cnf"
        config.write_text(
            "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n"
            "[dn]\nCN=loopback-test\n[ext]\nbasicConstraints=critical,CA:FALSE\n"
            f"subjectAltName=IP:{ip}\nextendedKeyUsage=serverAuth\n",
            encoding="ascii",
        )
        subprocess.run(
            [
                executable,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-config",
                str(config),
            ],
            check=True,
            capture_output=True,
            timeout=15,
        )
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(cert, key)
        client = ssl.create_default_context(cafile=str(cert))
        return server, client


@pytest.fixture(scope="module")
def contexts():
    return _contexts(HOST)


async def test_bidirectional_tls_with_independent_grants(contexts):
    server, client = contexts
    host, caller = Authority(), Authority()
    token = new_token()
    hosted = host.start()

    async def steer(work, key, mode, text):
        assert mode == "steer" and text == "reverse message"
        work.report(key, "delivered")
        work.finish()

    local = caller.start(handler=steer, modes={"steer"})
    forward = Grant({"observe.status"}, {hosted.ref})
    reverse = Grant({"intervene.steer"}, {local.ref})
    async with (
        asyncio.timeout(5),
        serve_tls(host, {token: forward}, HOST, 0, tls=server) as listener,
        connect_tls(
            caller, host.id, token, HOST, listener.port, tls=client, reverse=reverse
        ) as remote,
    ):
        (back,) = listener.links
        assert (remote.authority, back.authority) == (host.id, caller.id)
        status, receipt = await asyncio.gather(
            remote.status(hosted.ref), back.steer(local.ref, "reverse message")
        )
        assert status["state"] == "active"
        result = await back.wait_receipt(local.ref, receipt["id"])
        assert result["evidence"][-1]["stage"] == "delivered"
        with pytest.raises(RpcError) as denied:
            await back.status(local.ref)
        assert denied.value.code == DENIED
        with pytest.raises(RpcError) as duplicate:
            await remote.call("hello")
        assert duplicate.value.code == -32000


async def test_tls_default_reverse_grant_is_empty(contexts):
    server, client = contexts
    host, caller = Authority(), Authority()
    token = new_token()
    async with (
        serve_tls(host, {token: Grant({"discover"})}, HOST, 0, tls=server) as listener,
        connect_tls(caller, host.id, token, HOST, listener.port, tls=client) as remote,
    ):
        assert await remote.resources("execution") == []
        (back,) = listener.links
        with pytest.raises(RpcError) as denied:
            await back.resources("execution")
        assert denied.value.code == DENIED


@pytest.mark.parametrize("reason", ["authority", "token", "hostname", "untrusted", "unchecked"])
async def test_tls_rejects_invalid_binding(reason, contexts):
    server, client = contexts
    host, caller = Authority(), Authority()
    token = new_token()
    target, supplied, expected = host.id, token, RpcError
    if reason == "authority":
        target = Authority().id
    elif reason == "token":
        supplied = new_token()
    elif reason == "hostname":
        # The bad hostname appears only in the certificate. Always dial HOST.
        server, client = _contexts("127.0.0.2")
        expected = ssl.SSLCertVerificationError
    elif reason == "untrusted":
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        expected = ssl.SSLCertVerificationError
    else:
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        expected = ValueError

    async with serve_tls(host, {token: Grant()}, HOST, 0, tls=server) as listener:
        with pytest.raises(expected) as failure:
            async with connect_tls(caller, target, supplied, HOST, listener.port, tls=client):
                pytest.fail("Invalid connection accepted")
        assert not listener.links
        if reason in {"authority", "token"}:
            assert failure.value.code == (-32000 if reason == "authority" else DENIED)
            assert supplied not in str(failure.value)


async def test_client_checks_authority_in_hello_reply(contexts):
    server, client = contexts
    target = Authority().id
    closed = asyncio.Event()

    async def wrong_endpoint(reader, writer):
        try:
            request = json.loads(await reader.readline())
            result = {"version": VERSION, "authority": Authority().id}
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
            writer.write(json.dumps(response).encode() + b"\n")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            closed.set()

    async with (
        asyncio.timeout(5),
        await asyncio.start_server(wrong_endpoint, HOST, 0, ssl=server) as listener,
    ):
        port = listener.sockets[0].getsockname()[1]
        with pytest.raises(RpcError) as failure:
            async with connect_tls(Authority(), target, new_token(), HOST, port, tls=client):
                pytest.fail("Mismatched hello reply accepted")
        assert failure.value.code == -32000
        await closed.wait()


@pytest.mark.parametrize("method", ["resources.list", "hello"])
async def test_tls_requires_valid_initialization(contexts, method):
    server, client = contexts
    host = Authority()
    token = new_token()

    async def unexpected(*_args):
        pytest.fail("Received a call before initialization")

    async with serve_tls(host, {token: Grant({"discover"})}, HOST, 0, tls=server) as listener:
        stream = await asyncio.open_connection(
            HOST, listener.port, ssl=client, limit=MAX_FRAME_BYTES
        )
        peer = Peer(*stream, unexpected, allow_notifications=False)
        peer.start()
        try:
            params = {"kind": "execution"}
            if method == "hello":
                params = {
                    "version": "unrecognized",
                    "authority": Authority().id,
                    "target": host.id,
                    "token": token,
                }
            with pytest.raises(RpcError) as err:
                await peer.call(method, params, timeout=3)
            assert err.value.code == -32000
            assert not listener.links
        finally:
            await peer.close()
