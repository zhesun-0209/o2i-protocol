"""Run an independent Node.js implementation against the Python host."""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from o2i import new_token

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is optional")
@pytest.mark.parametrize("args,mode", [((), "steer"), (("--invite",), "response")])
async def test_node_to_python(args, mode):
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        env = {
            **os.environ,
            "O2I_TOKEN": new_token(),
            "XDG_RUNTIME_DIR": folder,
            "PYTHONPATH": str(ROOT / "src"),
        }
        children = []
        try:
            async with asyncio.timeout(10):
                host = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "examples/publisher.py",
                    *args,
                    cwd=ROOT,
                    env=env,
                    stdout=asyncio.subprocess.PIPE,
                )
                children.append(host)
                authority, path = (await host.stdout.readline()).decode().strip().split(maxsplit=1)
                peer = await asyncio.create_subprocess_exec(
                    "node",
                    "examples/peer.mjs",
                    authority,
                    path,
                    cwd=ROOT,
                    env=env,
                    stdout=asyncio.subprocess.PIPE,
                )
                children.append(peer)
                output, _ = await peer.communicate()
                assert peer.returncode == 0
                assert b"Inbox accepted one note without changing the execution" in output
                assert f"({mode} delivered)" in output.decode()
                assert await host.wait() == 0
        finally:
            for child in children:
                if child.returncode is None:
                    child.kill()
                    await child.wait()
