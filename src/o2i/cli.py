"""Discover peers, review a single execution, or run the offline demonstration."""

import argparse
import asyncio
import json
import os

from .discovery import LocalDirectory
from .model import VERSION, Ref
from .wire import RpcError


async def _review(options, token):
    from .connection import connect_local
    from .reviewer import Reviewer
    from .runtime import Authority

    owner = options.authority
    notify = Ref(owner, "agent", options.notify) if options.notify else None
    follow = Ref(owner, "context", options.follow) if options.follow else None
    context = Ref(owner, "context", options.context) if options.context else None
    if notify and context is None:
        context = follow
    directory = LocalDirectory(options.directory)
    cursor = options.after if follow else 0
    session = None
    retries = options.retries
    while True:
        try:
            async with connect_local(Authority(), owner, token, directory=directory) as remote:
                while True:
                    if session is None:
                        submitted = None
                        if follow:
                            target = await anext(remote.follow(follow, after=cursor))
                            print(json.dumps({"execution": target.id, "index": cursor}), flush=True)
                        else:
                            target = Ref(owner, "execution", options.execution)
                        session = Reviewer(
                            remote,
                            target,
                            notify=notify,
                            context=context,
                            steer=options.steer,
                            after=0 if follow else options.after,
                        )
                    else:
                        # Keep the event cursor and action ID across link loss.
                        session.remote = remote
                    while not session.closed:
                        rows = await session.review(wait_ms=0 if options.once else 15000)
                        for row in rows:
                            if row["action"] == "steer":
                                submitted = row["id"]
                            print(json.dumps({"execution": target.id, **row}), flush=True)
                        if options.once:
                            return
                    if not follow:
                        return
                    summary = {"execution": target.id, "closed": True, "cursor": session.cursor}
                    if submitted:
                        summary["receipt"] = await remote.receipt(target, submitted)
                    print(json.dumps(summary), flush=True)
                    cursor += 1
                    session = None
        except (OSError, LookupError):
            if not retries:
                raise
            retries -= 1
            await asyncio.sleep(0.25)


def main():
    parser = argparse.ArgumentParser(prog="o2i")
    parser.add_argument("--version", action="version", version=f"O2I wire {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    from .check import configure, run
    from .codex import Codex, NativeError
    from .codex.cli import configure as configure_codex
    from .codex.cli import serve

    configure_codex(commands)
    configure(commands.add_parser("check", help="Check an adapter or inspect a live execution"))
    commands.add_parser("demo", help="Run a two-process offline demonstration")
    discover = commands.add_parser("discover", help="List local candidates without connecting")
    discover.add_argument("--directory", help="Private runtime directory")
    review = commands.add_parser("review", help="Review one execution or follow a context")
    review.add_argument(
        "authority", help="Expected authority UUID. Pass its credential via O2I_TOKEN."
    )
    review.add_argument("execution", nargs="?", help="Exact execution ID")
    review.add_argument("--follow", metavar="CONTEXT", help="Watch each turn of a context")
    review.add_argument(
        "--retries", type=int, default=0, help="Reconnect to this authority on link loss"
    )
    review.add_argument("--directory", help="Private runtime directory")
    review.add_argument("--steer", action="store_true", help="Allow one targeted correction")
    review.add_argument("--notify", metavar="AGENT", help="Send mail when not steering")
    review.add_argument("--context", help="Exact recipient inbox partition")
    review.add_argument(
        "--after",
        type=int,
        default=0,
        help="Event cursor or number of completed turns with --follow",
    )
    review.add_argument("--once", action="store_true", help="Read current events and exit")
    options = parser.parse_args()
    if options.command == "check":
        raise SystemExit(asyncio.run(run(options)))
    if options.command == "demo":
        from .demo import demo

        asyncio.run(demo())
    elif options.command in ("review", "sessions", "serve", "attach"):
        token = os.environ.pop("O2I_TOKEN", None)
        if options.command != "sessions":
            from .connection import _valid

            if not _valid(token):
                parser.error("Set O2I_TOKEN using o2i.new_token() and share it privately.")
        try:
            if options.command == "sessions":
                print(json.dumps(asyncio.run(Codex.sessions(socket=options.socket)), indent=2))
            elif options.command == "review":
                if bool(options.execution) == bool(options.follow) or (
                    options.follow and options.once
                ):
                    parser.error(
                        "Choose an execution or --follow CONTEXT. Use --once only with an execution."
                    )
                if (options.context and not options.notify) or min(
                    options.after, options.retries
                ) < 0:
                    parser.error(
                        "Use --context only with --notify and nonnegative --after and --retries"
                    )
                asyncio.run(_review(options, token))
            else:
                asyncio.run(serve(options, token))
        except (asyncio.CancelledError, KeyboardInterrupt):
            return
        except (NativeError, ValueError, OSError, LookupError, RpcError) as error:
            parser.exit(1, f"o2i: {str(error) or type(error).__name__}\n")
    else:
        entries = LocalDirectory(options.directory).discover()
        print(
            json.dumps(
                [
                    {"authority": e.authority, "label": e.label, "path": str(e.path)}
                    for e in entries
                ],
                indent=2,
            )
        )
