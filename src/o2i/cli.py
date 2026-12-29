"""Discover peers, review a single execution, or run the offline demonstration."""

import argparse
import asyncio
import json
import os

from .discovery import LocalDirectory
from .model import VERSION, Ref


async def _review(options, token):
    from .connection import connect_local
    from .reviewer import Reviewer
    from .runtime import Authority

    owner = options.authority
    target = Ref(owner, "execution", options.execution)
    notify = Ref(owner, "agent", options.notify) if options.notify else None
    context = Ref(owner, "context", options.context) if options.context else None
    directory = LocalDirectory(options.directory)
    async with connect_local(Authority(), owner, token, directory=directory) as remote:
        session = Reviewer(
            remote, target, notify=notify, context=context, steer=options.steer, after=options.after
        )
        while not session.closed:
            rows = await session.review(wait_ms=0 if options.once else 15000)
            for row in rows:
                print(json.dumps(row), flush=True)
            if options.once:
                return


def main():
    parser = argparse.ArgumentParser(prog="o2i")
    parser.add_argument("--version", action="version", version=f"O2I wire {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    from .check import configure, run

    configure(commands.add_parser("check", help="Check an adapter or inspect a live execution"))
    commands.add_parser("demo", help="Run a two-process offline demonstration")
    discover = commands.add_parser("discover", help="List local candidates without connecting")
    discover.add_argument("--directory", help="Private runtime directory")
    review = commands.add_parser("review", help="Watch one local execution. Read-only by default.")
    review.add_argument(
        "authority", help="Expected authority UUID. Pass its credential via O2I_TOKEN."
    )
    review.add_argument("execution", help="Exact execution ID")
    review.add_argument("--directory", help="Private runtime directory")
    review.add_argument("--steer", action="store_true", help="Allow one targeted correction")
    review.add_argument("--notify", metavar="AGENT", help="Send mail when not steering")
    review.add_argument("--context", help="Exact recipient inbox partition")
    review.add_argument("--after", type=int, default=0, help="Last processed event sequence")
    review.add_argument("--once", action="store_true", help="Read current events and exit")
    options = parser.parse_args()
    if options.command == "check":
        raise SystemExit(asyncio.run(run(options)))
    if options.command == "demo":
        from .demo import demo

        asyncio.run(demo())
    elif options.command == "review":
        token = os.environ.get("O2I_TOKEN")
        if not token or (options.context and not options.notify) or options.after < 0:
            parser.error(
                "Set O2I_TOKEN, use --context only with --notify and pass nonnegative --after"
            )
        asyncio.run(_review(options, token))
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
