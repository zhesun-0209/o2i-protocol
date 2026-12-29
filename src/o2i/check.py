"""Bounded O2I checks for a disposable adapter fixture or a read-only connection."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from importlib import import_module
from uuid import uuid4

from .client import Remote
from .connection import connect_local
from .discovery import LocalDirectory
from .model import MODES, VERSION, Grant, Ref, identifier, keys, string, uint
from .protocol import dispatch
from .runtime import CONFLICT, DENIED, GAP, STALE, UNSUPPORTED, Authority, Execution
from .wire import RpcError


def configure(parser: argparse.ArgumentParser):
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--adapter", help="reference (default) or a trusted module:factory")
    target.add_argument("--authority", help="Read-only inspection of an existing local host")
    parser.add_argument("--execution", help="Execution ID for --authority")
    parser.add_argument("--directory", help="Private socket directory for --authority")
    parser.add_argument("--json", action="store_true", help="Print machine-readable results")


def _check(condition):
    # Checks must still run with python -O.
    if not condition:
        raise ValueError("Conformance check failed")


def _results():
    return dict.fromkeys(
        ("identity", "events", "isolation", *MODES, "replay", "receipts", "stale", "native_effect"),
        "UNVERIFIED",
    )


def _operation_id(item):
    _check(item["kind"] in ("read", "search", "write", "execute", "interact", "delegate", "other"))
    return identifier(item["operation_id"])


def _snapshot_details(state):
    # This probe requires both status and event access, so details are visible.
    if "progress" in state:
        _check("progress" in state["observations"])
        keys(state["progress"], "text")
        string(state["progress"]["text"], 2048)
    opened = {}
    if "operations" in state["observations"]:
        _check(type(state.get("operations_truncated")) is bool)
        items = state.get("open_operations")
        _check(isinstance(items, list) and len(items) <= 64)
        _check(not state["operations_truncated"] or len(items) == 64)
        for item in items:
            keys(item, "operation_id kind phase")
            key = _operation_id(item)
            _check(key not in opened and item["phase"] in ("requested", "started"))
            opened[key] = item
    else:
        _check(not {"open_operations", "operations_truncated"} & state.keys())
    return opened


def _sample(event, state, opened):
    keys(event, "seq at type data")
    _check(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", string(event["at"])))
    datetime.fromisoformat(event["at"])  # Reject impossible dates even with a valid shape.
    name, data = identifier(event["type"]), event["data"]
    _check(isinstance(data, dict))
    Execution._checked_data(data)
    if name == "execution.started":
        _check(data == {} and not opened and "progress" not in state)
    elif name == "execution.ended":
        _check(data == {"state": state["state"]})
    elif name == "progress.updated":
        _check(data == state.get("progress"))
    elif name in ("operation.requested", "operation.started", "operation.ended"):
        _check("operations" in state["observations"])
        if name == "operation.ended":
            keys(data, "operation_id kind outcome", "artifact")
            _check(_operation_id(data) not in opened)
            _check(data["outcome"] in ("succeeded", "failed", "denied", "cancelled", "unknown"))
            if "artifact" in data:
                identifier(data["artifact"])
        else:
            keys(data, "operation_id kind")
            item = opened.get(_operation_id(data))
            if item is None:
                _check(state["operations_truncated"])
            else:
                _check(item == {**data, "phase": name.split(".")[1]})
    else:
        _check(not name.startswith(("execution.", "operation.", "progress.")))


async def _observe(remote, target, checks):
    checks["identity"] = "FAIL"
    state = await remote.status(target)
    keys(
        state,
        "ref state cursor modes allowed observations",
        "agent context progress open_operations operations_truncated",
    )
    _check(target.kind == "execution" and Ref.parse(state["ref"]) == target)
    for kind in ("agent", "context"):
        if kind in state:
            link = Ref.parse(state[kind])
            _check(link.kind == kind and link.authority == target.authority)
    for field in ("modes", "allowed", "observations"):
        _check(isinstance(state[field], list) and len(state[field]) == len(set(state[field])))
    modes, allowed = set(state["modes"]), set(state["allowed"])
    _check(allowed <= modes <= set(MODES))
    _check(state["state"] in ("active", "completed", "interrupted", "failed"))
    _check(state["state"] == "active" or not allowed)
    _check(set(state["observations"]) <= {"progress", "operations"})
    opened = _snapshot_details(state)
    cursor = uint(state["cursor"])
    _check(cursor >= 1)
    checks["identity"] = "PASS"
    for mode in MODES:
        if mode not in modes:
            checks[mode] = "UNSUPPORTED"

    # Fetch one witnessed position even when a long-running host retains only a suffix.
    checks["events"] = "FAIL"
    try:
        page = await remote.read(target, after=cursor - 1, limit=1)
    except RpcError as exc:
        # The chosen position may have expired while the execution kept running.
        if exc.code != GAP or state["state"] != "active":
            raise
        _check(cursor < uint(exc.data["earliest"]) <= uint(exc.data["cursor"]))
        checks["events"] = "UNVERIFIED"
        return state
    keys(page, "items cursor closed")
    _check(isinstance(page["items"], list) and len(page["items"]) == 1)
    (event,) = page["items"]
    _sample(event, state, opened)
    _check(uint(page["cursor"]) == uint(event["seq"]) == cursor)
    _check((event["type"] == "execution.started") == (cursor == 1))
    if state["state"] == "active":
        _check(page["closed"] is False and event["type"] != "execution.ended")
    else:
        _check(page["closed"] is True and event["type"] == "execution.ended")
    checks["events"] = "PASS"
    return state


async def inspect_execution(remote: Remote, target: Ref) -> dict[str, str]:
    """Inspect a pinned target on an authenticated local or TLS connection. Never send input."""
    checks = _results()
    await _observe(remote, target, checks)
    return checks


@asynccontextmanager
async def reference(owner, agent, context, calls):
    async def apply(work, key, mode, text):
        calls.append((work.ref, mode, text))
        if mode == "steer":
            work.report(key, "delivered")
        else:
            work.finish("interrupted")

    yield owner.start(agent, context, handler=apply, modes=MODES)


class _Local:
    def __init__(self, owner, grant):
        self.owner, self.grant = owner, grant

    async def call(self, method, params):
        return await dispatch(self.owner, self.grant, method, params)


async def _expect(code, request):
    try:
        await request
    except RpcError as exc:
        _check(exc.code == code)
    else:
        raise ValueError("Expected a protocol refusal")


async def _probe_action(remote, work, mode):
    target = work.ref
    key = str(uuid4())
    args = (target, "O2I probe " + key) if mode == "steer" else (target,)
    submit = getattr(remote, mode)
    initial = await submit(*args, id=key)
    _check(initial["evidence"][0]["stage"] == "accepted")
    # Retry while the original dispatch can still be in flight.
    await submit(*args, id=key)
    if mode == "steer":
        await _expect(CONFLICT, submit(target, "Conflicting retry", id=key))
    receipt = await remote.receipt(target, key, after=1, wait_ms=1000)
    _check(receipt["execution"] == target.wire() and receipt["mode"] == mode)
    _check(receipt["id"] == key)
    stage = receipt["evidence"][-1]["stage"]
    if stage == "acknowledged":
        receipt = await remote.receipt(target, key, after=len(receipt["evidence"]), wait_ms=1000)
        stage = receipt["evidence"][-1]["stage"]
    if mode == "steer":
        _check(stage in ("acknowledged", "delivered", "model_visible", "unknown"))
    else:
        _check(stage == "interrupted" and receipt["closed"] and work.state == "interrupted")
    return args, key, stage


async def _exercise(bind, checks):
    owner = Authority()
    agent, ctx = owner.agent("Probe"), owner.context("Scratch")
    calls = []
    async with bind(owner, agent, ctx, calls) as work:
        target = work.ref
        _check(work.agent == agent and work.context == ctx and work.state == "active")
        scopes = {"observe.status", "observe.events", "intervene.steer", "intervene.interrupt"}
        grant = Grant(scopes, {target})
        remote = Remote(_Local(owner, grant), owner.id)
        state = await _observe(remote, target, checks)
        _check(set(state["allowed"]) == work.modes)

        checks["isolation"] = "FAIL"
        reader = Remote(_Local(owner, Grant({"observe.status"}, {target})), owner.id)
        limited = await reader.status(target)
        _check(limited["allowed"] == [] and not {"open_operations", "progress"} & limited.keys())
        await _expect(DENIED, reader.steer(target, "Forbid this"))
        await _expect(DENIED, reader.interrupt(target))
        await _expect(DENIED, reader.read(target))
        await _expect(DENIED, remote.status(owner.start().ref))
        foreign = Ref(str(uuid4()), "execution", target.id)
        await _expect(
            DENIED, dispatch(owner, Grant(scopes), "execution.get", {"target": foreign.wire()})
        )
        _check(not calls)
        checks["isolation"] = "PASS"

        if "steer" not in work.modes:
            await _expect(UNSUPPORTED, remote.steer(target, "Unsupported"))
        if "interrupt" not in work.modes:
            await _expect(UNSUPPORTED, remote.interrupt(target))
        probes, submissions = [], []
        for mode in MODES:
            if mode not in work.modes:
                continue
            checks[mode] = "FAIL"
            args, key, stage = await _probe_action(remote, work, mode)
            submissions.append((mode, args, key))
            probes.append((target, mode, args[1] if mode == "steer" else None))
            _check(calls == probes)
            checks[mode] = "UNVERIFIED" if stage in ("acknowledged", "unknown") else "PASS"
            other = Remote(_Local(owner, Grant(scopes, {target})), owner.id)
            await _expect(DENIED, other.receipt(target, key))
        if work.state == "active":
            work.finish()
        await _observe(remote, target, checks)
        if probes:
            checks["receipts"] = "PASS"
            checks["replay"] = "FAIL"
            again = Remote(_Local(owner, grant), owner.id)
            for mode, args, key in submissions:
                replay = await getattr(again, mode)(*args, id=key)
                _check(replay == await remote.receipt(target, key) and replay["closed"])
            await asyncio.sleep(0)
            _check(calls == probes)
            checks["replay"] = "PASS"
    if probes:
        checks["stale"] = "FAIL"
        async with bind(owner, agent, ctx, calls) as successor:
            _check(
                successor.ref != target and successor.context == ctx and successor.agent == agent
            )
            for mode, args, _ in submissions:
                await _expect(STALE, getattr(remote, mode)(*args))
            await asyncio.sleep(0)
            _check(calls == probes and successor.state == "active")
            successor.finish()
        checks["stale"] = "PASS"


async def run(options) -> int:
    checks = _results()
    external = options.authority is not None
    report = {
        "wire": VERSION,
        "mode": "read-only" if external else "fixture",
        "checks": checks,
    }
    try:
        async with asyncio.timeout(15):
            if any(
                value == ""
                for value in (
                    options.authority,
                    options.execution,
                    options.directory,
                    options.adapter,
                )
            ):
                raise ValueError("Empty target option")
            if external:
                ref = Ref(options.authority, "execution", options.execution)
                async with connect_local(
                    Authority(),
                    options.authority,
                    os.environ["O2I_TOKEN"],
                    directory=LocalDirectory(options.directory),
                ) as remote:
                    await _observe(remote, ref, checks)
            else:
                if options.execution is not None or options.directory is not None:
                    raise ValueError("An external execution needs --authority")
                bind = reference
                if options.adapter not in (None, "reference"):
                    module, symbol = options.adapter.split(":", 1)
                    bind = getattr(import_module(module), symbol)
                await _exercise(bind, checks)
    except Exception as error:
        # A fixture error may contain tokens, input, process paths or raw events.
        report["error"] = type(error).__name__
        if isinstance(error, RpcError):
            report["code"] = error.code
        if "FAIL" not in checks.values():
            checks["probe"] = "FAIL"
    if options.json:
        print(json.dumps(report))
    else:
        print(f"O2I {VERSION}   {report['mode']}")
        for name, result in checks.items():
            print(f"{name:<20} {result}")
        if "error" in report:
            print(f"Probe stopped ({report['error']})")
    return int("FAIL" in checks.values())
