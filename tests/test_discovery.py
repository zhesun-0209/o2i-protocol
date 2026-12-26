"""Local publication must be opt-in and never grant access to an execution."""

import asyncio
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest

from o2i.discovery import Descriptor, LocalDirectory

pytestmark = pytest.mark.skipif(os.name != "posix", reason="local Unix socket binding")


@pytest.fixture
def private_dir():
    # Keep socket paths below the AF_UNIX limit even on macOS.
    with TemporaryDirectory(dir="/tmp") as root:
        yield Path(root)


@pytest.fixture
def listener(private_dir):
    authority = str(uuid4())
    path = LocalDirectory(private_dir).socket_path(authority)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        path.chmod(0o600)
        server.listen()
        yield authority, path


def test_default_directory_and_unsafe_xdg(monkeypatch, private_dir):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(private_dir))
    directory = LocalDirectory()
    assert directory.path == private_dir / "o2i"
    assert directory.path.stat().st_mode & 0o777 == 0o700
    private_dir.chmod(0o755)
    with pytest.raises(PermissionError):
        LocalDirectory()


def test_private_directory_must_remain_private(private_dir):
    link = private_dir / "link"
    registry = LocalDirectory(private_dir / "real")
    link.symlink_to(registry.path, target_is_directory=True)
    with pytest.raises(PermissionError):
        LocalDirectory(link)
    registry.path.chmod(0o777)
    with pytest.raises(PermissionError):
        registry.discover()
    with pytest.raises(PermissionError):
        LocalDirectory(registry.path / "child")


def test_separate_readers_and_republication(private_dir, listener):
    authority, path = listener
    reader = LocalDirectory(private_dir)
    first, second = LocalDirectory(private_dir), LocalDirectory(private_dir)
    assert reader.discover() == []
    first.publish(authority, label="first")
    assert reader.resolve(authority) == Descriptor(authority, path, "first")
    entry = private_dir / f"{authority}.json"
    assert entry.stat().st_mode & 0o777 == 0o600
    second.publish(authority, label="second")
    first.withdraw(authority)
    assert reader.discover() == [Descriptor(authority, path, "second")]
    second.withdraw(authority)
    second.withdraw(authority)
    assert path.is_socket()
    assert reader.discover() == []


def test_endpoint_permissions_and_symlink(private_dir, listener):
    authority, path = listener
    publisher = LocalDirectory(private_dir)
    real = path.with_suffix(".other")
    path.rename(real)
    path.symlink_to(real)
    with pytest.raises(PermissionError):
        publisher.publish(authority)
    path.unlink()
    real.rename(path)
    publisher.publish(authority)
    path.chmod(0o660)
    assert publisher.discover() == []
    with pytest.raises(PermissionError):
        publisher.publish(authority)
    path.unlink()
    assert publisher.discover() == []


def test_unsafe_descriptors(private_dir, listener):
    authority, path = listener
    registry = LocalDirectory(private_dir)
    registry.publish(authority)
    entry = private_dir / f"{authority}.json"
    record = json.loads(entry.read_text())
    # Unknown fields cannot redirect a connection, even to another local socket.
    entry.write_text(json.dumps(dict(record, path="/tmp/other.sock")))
    assert registry.resolve(authority).path == path
    target = private_dir / "record"
    entry.rename(target)
    entry.symlink_to(target)
    assert registry.discover() == []
    entry.unlink()
    target.rename(entry)
    entry.chmod(0o644)
    assert registry.discover() == []
    entry.chmod(0o600)
    for text in [
        "[]",
        "{",
        " " * 4097 + json.dumps(record),
        json.dumps(dict(record, pid=0)),
        json.dumps(dict(record, pid=True)),
        json.dumps(dict(record, version="2.0")),
        json.dumps(dict(record, authority=str(uuid4()))),
        json.dumps(dict(record, label="unsafe\nlabel")),
    ]:
        entry.write_text(text)
        with pytest.raises(LookupError):
            registry.resolve(authority)
        assert registry.discover() == []


def test_identity_and_path_validation(private_dir):
    registry = LocalDirectory(private_dir)
    assert registry.socket_path("00000000-0000-4000-8000-000000000000").name == (
        "aaaaaaaaabaabaaaaaaaaaaaaa.sock"
    )
    for invalid in ("../bad", "", "//", str(uuid4()).replace("-", ""), "1" * 32):
        with pytest.raises(ValueError):
            registry.resolve(invalid)
    (private_dir / "junk.json").touch()
    assert registry.discover() == []


def test_wait_before_publication(private_dir, listener):
    async def scenario():
        authority, path = listener
        reader = LocalDirectory(private_dir)
        with pytest.raises(TimeoutError):
            await reader.wait_for(authority, timeout=0)
        waiter = asyncio.create_task(reader.wait_for(authority))
        await asyncio.sleep(0)
        assert not waiter.done()
        LocalDirectory(private_dir).publish(authority)
        assert await waiter == Descriptor(authority, path)
        assert await reader.wait_for(authority, timeout=0) == Descriptor(authority, path)

    asyncio.run(scenario())


def test_crashed_publisher_does_not_require_a_cleanup_daemon(private_dir):
    authority = str(uuid4())
    script = """
import socket, sys
from o2i.discovery import LocalDirectory
directory = LocalDirectory(sys.argv[1])
authority = sys.argv[2]
listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
path = directory.socket_path(authority)
listener.bind(str(path))
path.chmod(0o600)
listener.listen()
directory.publish(authority)
"""
    subprocess.run(
        [sys.executable, "-c", script, str(private_dir), authority],
        check=True,
        env=dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path)),
        timeout=10,
    )
    reader = LocalDirectory(private_dir)
    assert reader.socket_path(authority).is_socket()
    assert (private_dir / f"{authority}.json").is_file()
    assert reader.discover() == []
