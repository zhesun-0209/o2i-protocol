"""Opt-in discovery of local Unix socket candidates for O2I authorities."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .model import VERSION


@dataclass(frozen=True, slots=True)
class Descriptor:
    """An unverified candidate. Only a connection can establish peer identity."""

    authority: str
    path: Path
    label: str | None = None


def _private(path: Path, kind: int, mode: int) -> None:
    info = path.lstat()
    if info.st_uid != os.geteuid() or info.st_mode != (kind | mode):
        raise PermissionError(f"Expected a private, owner-only object at {path}")


def _prepare(path: Path) -> None:
    # Check the parent chain before creating anything. Permit system symlinks
    # such as macOS /tmp and sticky temporary directories.
    if ".." in path.parts:
        raise ValueError("Discovery paths cannot contain '..'")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode) and info.st_uid == 0:
            info = parent.stat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in {0, os.geteuid()}
            or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)
        ):
            raise PermissionError(f"Unsafe discovery parent: {parent}")
    path.mkdir(mode=0o700, exist_ok=True)
    _private(path, stat.S_IFDIR, 0o700)


def _validate_label(label: str | None) -> None:
    if label is not None and (
        not isinstance(label, str) or not 1 <= len(label) <= 120 or not label.isprintable()
    ):
        raise ValueError("Expected a printable label of 1 to 120 characters")


class LocalDirectory:
    """A per-user directory of independent local publishers. No daemon is required."""

    def __init__(self, path: str | Path | None = None):
        if path is None:
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            if runtime:
                if not Path(runtime).is_absolute():
                    raise ValueError("XDG_RUNTIME_DIR must be absolute")
                _private(Path(runtime), stat.S_IFDIR, 0o700)
            path = Path(runtime) / "o2i" if runtime else Path(f"/tmp/o2i-{os.geteuid()}")
        self.path = Path(path).absolute()
        _prepare(self.path)
        self._published: dict[str, int] = {}

    def socket_path(self, authority: str) -> Path:
        """Derive the endpoint from a canonical UUID, never from file content."""
        if not isinstance(authority, str):
            raise TypeError("Expected an authority UUID string")
        uid = UUID(authority)
        if str(uid) != authority:
            raise ValueError("Expected a canonical authority UUID")
        # Short enough for a typical macOS temporary directory.
        stem = base64.b32encode(uid.bytes).decode("ascii").rstrip("=").lower()
        return self.path / f"{stem}.sock"

    def publish(self, authority: str, *, label: str | None = None) -> None:
        """Atomically announce a listening socket owned by the current user."""
        _private(self.path, stat.S_IFDIR, 0o700)
        _private(self.socket_path(authority), stat.S_IFSOCK, 0o600)
        _validate_label(label)
        record = {"version": VERSION, "authority": authority, "pid": os.getpid(), "label": label}
        fd, staging = tempfile.mkstemp(dir=self.path)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(json.dumps(record).encode())
                inode = os.fstat(fd).st_ino
            os.replace(staging, self.path / f"{authority}.json")
            self._published[authority] = inode
        finally:
            Path(staging).unlink(missing_ok=True)

    def withdraw(self, authority: str) -> None:
        """Retire this publisher's descriptor. The listener owns its socket."""
        _private(self.path, stat.S_IFDIR, 0o700)
        inode = self._published.pop(authority, None)
        if inode is None:
            return
        entry = self.path / f"{authority}.json"
        try:
            if entry.lstat().st_ino == inode:
                entry.unlink()
        except FileNotFoundError:
            pass

    def resolve(self, authority: str) -> Descriptor:
        """Look up a candidate by exact identity. Ignore stale or malformed records."""
        _private(self.path, stat.S_IFDIR, 0o700)
        endpoint = self.socket_path(authority)
        entry = self.path / f"{authority}.json"
        try:
            _private(endpoint, stat.S_IFSOCK, 0o600)
            _private(entry, stat.S_IFREG, 0o600)
            fd = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                raw = stream.read(4097)
            if len(raw) > 4096:
                raise ValueError
            record = json.loads(raw.decode("utf-8"))
            if (
                not isinstance(record, dict)
                or record.get("version") != VERSION
                or record.get("authority") != authority
                or type(record.get("pid")) is not int
                or record["pid"] <= 0
            ):
                raise ValueError
            label = record.get("label")
            _validate_label(label)
            os.kill(record["pid"], 0)  # Existence check, sends no signal.
        except (OSError, ValueError, OverflowError, RecursionError):
            raise LookupError(authority) from None
        return Descriptor(authority, endpoint, label)

    def discover(self) -> list[Descriptor]:
        """Enumerate candidates, including publishers that started after this reader."""
        _private(self.path, stat.S_IFDIR, 0o700)
        found = []
        for entry in sorted(self.path.glob("*.json")):
            try:
                found.append(self.resolve(entry.stem))
            except (LookupError, ValueError):
                continue
        return found

    async def wait_for(self, authority: str, timeout: float = 5) -> Descriptor:
        """Poll for a specific publisher until it appears or the deadline expires."""
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("Expected a finite, nonnegative timeout")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            try:
                return self.resolve(authority)
            except LookupError:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise TimeoutError(authority) from None
                await asyncio.sleep(min(remaining, 0.05))
