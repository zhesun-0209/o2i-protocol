"""Black-box reads are inert. Only owned, disposable fixtures receive probe inputs."""

import argparse
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from o2i import Authority, Grant, LocalDirectory, Ref, RpcError, new_token, serve_local
from o2i.check import configure, inspect_execution, run
from o2i.runtime import GAP


async def invoke(capsys, *args, expected=0):
    parser = argparse.ArgumentParser()
    configure(parser)
    assert await run(parser.parse_args([*args, "--json"])) == expected
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("name", ["reference", "examples.check_codex:bind"])
async def test_kit_fixture(name, capsys, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    report = await invoke(capsys, "--adapter", name)
    assert report["mode"] == "fixture" and report["wire"] == "0.3"
    checks = report["checks"]
    assert checks.pop("native_effect") == "UNVERIFIED"
    assert checks and set(checks.values()) == {"PASS"}


@pytest.mark.parametrize("modes", [[], ["steer"], ["interrupt"]])
async def test_optional_capabilities(modes, capsys, monkeypatch):
    @asynccontextmanager
    async def custom(owner, agent, context, calls):
        async def apply(work, key, mode, text):
            calls.append((work.ref, mode, text))
            if mode == "interrupt":
                work.finish("interrupted")
            else:
                work.report(key, "delivered")

        yield owner.start(agent, context, modes=modes, handler=apply)

    monkeypatch.setattr("o2i.check.reference", custom)
    report = await invoke(capsys)
    for mode in ("steer", "interrupt"):
        assert report["checks"][mode] == ("PASS" if mode in modes else "UNSUPPORTED")
    assert report["checks"]["stale"] == ("PASS" if modes else "UNVERIFIED")


async def test_broken_fixture_detects_double_native_write(capsys, monkeypatch):
    @asynccontextmanager
    async def custom(owner, agent, context, calls):
        async def apply(work, key, mode, text):
            calls.extend([(work.ref, mode, text)] * 2)
            work.report(key, "delivered")

        yield owner.start(agent, context, modes=["steer"], handler=apply)

    monkeypatch.setattr("o2i.check.reference", custom)
    report = await invoke(capsys, expected=1)
    assert report["checks"]["steer"] == "FAIL"
    assert report["checks"]["replay"] == "UNVERIFIED"


async def test_secret_in_fixture_exception_never_logged(capsys, monkeypatch):
    def custom(*args):
        raise RuntimeError("secure fixture content")

    monkeypatch.setattr("o2i.check.reference", custom)
    report = await invoke(capsys, expected=1)
    assert report["error"] == "RuntimeError" and "secure fixture content" not in str(report)


@pytest.mark.skipif(os.name != "posix", reason="Local inspection uses Unix sockets")
@pytest.mark.parametrize("terminal", [True, False])
async def test_black_box_read_only_even_on_fully_authorized_connection(
    terminal, capsys, monkeypatch
):
    owner = Authority(retention=1)
    calls = []

    async def control(*args):
        calls.append(args)

    work = owner.start(modes=("steer", "interrupt"), handler=control, observations=["progress"])
    work.progress("Sensitive test data")
    if terminal:
        work.finish()
    initial = work.cursor
    token = new_token()
    monkeypatch.setenv("O2I_TOKEN", token)
    grant = Grant({"observe.status", "observe.events", "intervene.steer", "intervene.interrupt"})
    with TemporaryDirectory(dir="/tmp") as root:
        async with serve_local(owner, {token: grant}, directory=LocalDirectory(root)):
            report = await invoke(
                capsys, "--authority", owner.id, "--execution", work.ref.id, "--directory", root
            )
    assert report["mode"] == "read-only"
    assert report["checks"]["events"] == "PASS"
    assert report["checks"]["steer"] == report["checks"]["interrupt"] == "UNVERIFIED"
    assert not calls and not work.receipts and work.cursor == initial
    assert token not in str(report) and "Sensitive" not in str(report)


async def test_external_snapshot_must_match_exact_ref():
    target = Authority().start().ref

    class WrongTarget:
        async def status(self, ref):
            return {"ref": Ref(ref.authority, "execution", "another").wire()}

    with pytest.raises(ValueError):
        await inspect_execution(WrongTarget(), target)


async def test_external_history_gap_is_not_a_pass():
    work = Authority().start()

    class Retained:
        async def status(self, ref):
            return {
                "ref": ref.wire(),
                "state": "active",
                "modes": [],
                "allowed": [],
                "cursor": 1,
                "observations": [],
            }

        async def read(self, ref, after, limit):
            raise RpcError(GAP, "Expired", {"earliest": 2, "cursor": 4})

    checks = await inspect_execution(Retained(), work.ref)
    assert checks["identity"] == "PASS" and checks["events"] == "UNVERIFIED"


def test_cli_adapter_and_invalid_mixed_targets():
    root = Path(__file__).resolve().parents[1]
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "o2i",
        "check",
        "--json",
        "--adapter",
        "examples.check_codex:bind",
    ]
    opts = {
        "env": {**os.environ, "PYTHONPATH": str(root / "src")},
        "cwd": root,
        "capture_output": True,
        "timeout": 5,
    }
    report = json.loads(subprocess.run(cmd, check=True, **opts).stdout)
    assert report["mode"] == "fixture" and report["checks"]["stale"] == "PASS"
    invalid = subprocess.run([*cmd, "--authority", "example"], check=False, **opts)
    assert invalid.returncode == 2


async def test_missing_remote_target_never_falls_back_to_reference(capsys):
    report = await invoke(capsys, "--execution", "orphan", expected=1)
    assert report["checks"]["probe"] == "FAIL"
    assert "PASS" not in report["checks"].values()


@pytest.mark.parametrize(
    "flags",
    [
        ["--authority", "", "--execution", ""],
        ["--authority", ""],
        ["--adapter", ""],
        ["--directory", ""],
        ["--execution", ""],
    ],
)
async def test_empty_explicit_target_never_selects_reference(capsys, flags):
    report = await invoke(capsys, *flags, expected=1)
    assert "PASS" not in report["checks"].values()
    assert report["mode"] == ("read-only" if "--authority" in flags else "fixture")


async def test_check_operation_page_and_snapshot_agree():
    target = Authority().start().ref
    operation = {"operation_id": "id", "kind": "execute"}
    state = {
        "ref": target.wire(),
        "cursor": 2,
        "state": "active",
        "modes": [],
        "allowed": [],
        "observations": ["operations"],
        "operations_truncated": False,
        "open_operations": [{**operation, "phase": "requested"}],
    }
    event = {
        "at": "2026-06-18T11:23:00Z",
        "seq": 2,
        "type": "operation.requested",
        "data": operation,
    }

    class Sample:
        async def status(self, ref):
            return state

        async def read(self, ref, after, limit):
            return {"closed": False, "cursor": 2, "items": [event]}

    remote = Sample()
    assert (await inspect_execution(remote, target))["events"] == "PASS"
    event.update(type="operation.ended", data={**operation, "outcome": "failed"})
    with pytest.raises(ValueError):  # ended operation still listed as open
        await inspect_execution(remote, target)
    state["open_operations"] = []
    assert (await inspect_execution(remote, target))["events"] == "PASS"

    for delta in (
        {"at": "2026-02-30T12:11:10Z"},
        {"at": "2026-02-10T12:11:10+08:00"},
        {"type": "execution.invented"},
        {"type": "operation.invented"},
        {"type": "progress.updated", "data": {"text": "undeclared"}},
        {"data": {"outcome": "failed"}},
        {"data": {**operation, "outcome": "invented"}},
        {"type": "custom", "data": {"bytes": "😀" * 2049}},
    ):
        original = event.copy()
        event.update(delta)
        with pytest.raises(ValueError):
            await inspect_execution(remote, target)
        event.update(original)

    state.update(observations=[])
    del state["open_operations"], state["operations_truncated"]
    with pytest.raises(ValueError):  # observed operation with no declared family
        await inspect_execution(remote, target)
    event.update(type="custom", data={})
    assert (await inspect_execution(remote, target))["events"] == "PASS"
