"""Transport-independent request handlers. Caller grants are supplied by the host."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from copy import deepcopy
from itertools import islice

from .model import KINDS, MODES, Grant, Ref, authority_id, identifier, keys, string, uint
from .runtime import DENIED, GAP, STALE, Authority, Signal
from .wire import RpcError


def _require(condition):
    if not condition:
        raise RpcError(DENIED, "Access denied or resource unavailable")


def _page(params: dict) -> tuple[int, int]:
    limit = uint(params.get("limit", 64), 64)
    if not limit:
        raise ValueError
    return uint(params.get("after", 0)), limit


def _slice(items, after, limit):
    if after > len(items):
        raise ValueError
    page = items[after : after + limit]
    return {"items": page, "cursor": after + len(page)}


async def _poll(signal: Signal, params: dict, ready: Callable[[], bool]):
    delay = uint(params.get("wait_ms", 0), 15000) / 1000
    if delay:
        try:
            async with asyncio.timeout(delay):
                while not ready():
                    await signal.changed.wait()
        except TimeoutError:
            pass


async def dispatch(auth: Authority, grant: Grant, method: str, params: dict) -> dict:
    """Serve a single authenticated call. Never trust sender-supplied scopes."""
    try:
        return await _handle(auth, grant, method, params)
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        raise RpcError(-32602, "Invalid parameters") from error


async def _handle(auth: Authority, grant: Grant, method: str, p: dict) -> dict:
    scopes = grant.scopes
    if method == "resources.list":
        keys(p, "kind", "after limit")
        _require("discover" in scopes)
        if p["kind"] not in KINDS:
            raise ValueError
        source = auth.executions if p["kind"] == "execution" else auth.labels
        items = []
        for r in source:
            if r.kind == p["kind"] and grant.allows(r):
                item = {"ref": r.wire()}
                if r in auth.labels:
                    item["label"] = auth.labels[r]
                items.append(item)
        return _slice(items, *_page(p))

    if method == "messages.send":
        keys(p, "target id text", "context")
        agent = Ref.parse(p["target"])
        context = Ref.parse(p["context"]) if "context" in p else None
        if agent.kind != "agent" or (context is not None and context.kind != "context"):
            raise ValueError
        box = auth.inboxes.get((agent, context))
        _require(box is not None)
        return box.accept(grant, p["id"], p["text"])

    if method not in {
        "context.follow",
        "execution.get",
        "events.read",
        "intervention.submit",
        "intervention.get",
        "artifacts.list",
        "artifacts.read",
        "requests.list",
        "requests.respond",
        "requests.receipt",
    }:
        raise RpcError(-32601, "Method not found")
    ref = Ref.parse(p["target"])
    if ref.kind != ("context" if method == "context.follow" else "execution"):
        raise ValueError
    _require(ref.authority == auth.id and grant.allows(ref))

    if method == "context.follow":
        keys(p, "target", "after limit wait_ms")
        _require("context.follow" in scopes and ref in auth.members)
        after, limit = _page(p)

        def visible():
            return [r.wire() for r in auth.members[ref] if grant.allows(r)]

        await _poll(auth, p, lambda: len(visible()) != after)
        return _slice(visible(), after, limit)

    _require(ref in auth.executions)
    work = auth.executions[ref]

    if method == "execution.get":
        keys(p, "target")
        _require("observe.status" in scopes)
        result = {
            "ref": ref.wire(),
            "state": work.state,
            "cursor": work.cursor,
            "observations": sorted(work.observations),
            "modes": sorted(work.modes),
            "allowed": sorted(
                m for m in work.modes if work.state == "active" and f"intervene.{m}" in scopes
            ),
        }
        if "observe.events" in scopes:
            result.update(work.observation_snapshot())
        for link in (work.agent, work.context):
            if link is not None and "discover" in scopes and grant.allows(link):
                result[link.kind] = link.wire()
        return result

    if method == "events.read":
        keys(p, "target", "after limit wait_ms")
        _require("observe.events" in scopes)
        after, limit = _page(p)
        if after > work.cursor:
            raise ValueError
        await _poll(work, p, lambda: work.cursor > after or work.state != "active")
        earliest = work.events[0]["seq"]
        if after < earliest - 1:
            raise RpcError(GAP, "Event gap", {"earliest": earliest, "cursor": work.cursor})
        # In-process callers get the same isolation as a remote JSON decoder.
        start = after + 1 - earliest
        items = [deepcopy(event) for event in islice(work.events, start, start + limit)]
        cursor = after + len(items)
        return {
            "items": items,
            "cursor": cursor,
            "closed": cursor == work.cursor and work.state != "active",
        }

    if method == "intervention.submit":
        keys(p, "target id mode", "text")
        mode = p["mode"]
        if mode not in MODES or (mode == "steer") != ("text" in p):
            raise ValueError
        _require(f"intervene.{mode}" in scopes)
        text = string(p["text"]) if mode == "steer" else None
        receipt = work.submit(grant.subject, authority_id(p["id"]), mode, text)
        return receipt.snapshot(ref)

    if method in ("intervention.get", "requests.receipt"):
        keys(p, "target id", "after wait_ms")
        receipt = work.receipts.get(authority_id(p["id"]))
        _require(
            receipt is not None
            and grant.subject == receipt.subject
            and (method == "requests.receipt") == (receipt.mode == "response")
            and ("respond.input" if receipt.mode == "response" else f"intervene.{receipt.mode}")
            in scopes
        )
        after = uint(p.get("after", 0), len(receipt.evidence))
        await _poll(receipt, p, lambda: receipt.closed or len(receipt.evidence) > after)
        return receipt.snapshot(ref)

    if method == "artifacts.list":
        keys(p, "target", "after limit")
        _require("observe.artifacts" in scopes)
        return _slice(list(work.artifacts), *_page(p))

    if method == "artifacts.read":
        keys(p, "target id")
        _require("observe.artifacts" in scopes and identifier(p["id"]) in work.artifacts)
        return {"text": work.artifacts[p["id"]]}

    if method == "requests.list":
        keys(p, "target", "after wait_ms")
        _require(scopes & {"respond.input", "respond.approval"})
        anchor = authority_id(p["after"]) if "after" in p else None
        prefix = None

        def pending_page():
            nonlocal prefix
            visible = [
                (key, req)
                for key, req in work.pending.items()
                if req.visible(grant.subject) and f"respond.{req.kind}" in scopes
            ]
            visible.sort(key=lambda pair: pair[1].future is None)
            if anchor:
                for i, (key, _) in enumerate(visible):
                    if key == anchor:
                        # A new blocking request can move ahead of a pending input.
                        # Invalidate the wait instead of hiding that approval.
                        before = [rid for rid, _ in visible[:i]]
                        if prefix is not None and before != prefix:
                            raise RpcError(
                                STALE, "Request order changed. Refresh from the first page."
                            )
                        prefix = before
                        return visible[i + 1 : i + 17]
                raise RpcError(STALE, "Request cursor expired. Restart from the first page.")
            return visible[:16]

        await _poll(work, p, lambda: work.state != "active" or bool(pending_page()))
        return {
            "items": [
                {
                    "id": key,
                    "kind": req.kind,
                    "prompt": req.prompt,
                    "blocking": req.future is not None,
                }
                for key, req in pending_page()
            ]
        }

    keys(p, "target id answer")
    _require(scopes & {"respond.input", "respond.approval"})
    key = authority_id(p["id"])
    req = work.pending.get(key)
    if req is None or not req.visible(grant.subject):
        raise RpcError(STALE, "Request no longer pending")
    _require(f"respond.{req.kind}" in scopes)
    receipt = work.respond(key, grant.subject, p["answer"])
    if receipt is None:
        return {"resolved": True}
    return {"resolved": True, "receipt": receipt.snapshot(ref)}
