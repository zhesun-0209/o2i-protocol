"""Inspect candidates without access or run an isolated demonstration."""

import argparse
import asyncio
import json

from .discovery import LocalDirectory


def main():
    parser = argparse.ArgumentParser(prog="o2i")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run a two-process offline demonstration")
    discover = commands.add_parser("discover", help="List local candidates without connecting")
    discover.add_argument("--directory", help="Private runtime directory")
    options = parser.parse_args()
    if options.command == "demo":
        from .demo import demo

        asyncio.run(demo())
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
