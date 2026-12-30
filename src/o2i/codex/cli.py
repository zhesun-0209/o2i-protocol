"""Local Codex inventory and a foreground O2I server for a selected session."""

from __future__ import annotations

import asyncio
import json
import signal
from contextlib import suppress
from pathlib import Path

from ..discovery import LocalDirectory
from ..model import Grant
from .session import Codex


def configure(commands):
    sessions = commands.add_parser(
        "sessions", help="List loaded native sessions, without attaching"
    )
    sessions.add_argument("harness", choices=["codex"], nargs="?", default="codex")
    sessions.add_argument("--socket", help="Absolute path to a trusted Codex Unix socket")
    for name in ("attach", "serve"):
        parser = commands.add_parser(name, help="Publish one session as a local O2I authority")
        parser.add_argument("harness", choices=["codex"])
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument("--thread", help="Exact loaded thread ID from o2i sessions")
        if name == "serve":
            mode.add_argument(
                "--launch-file", type=Path, help="Run a private child with this prompt file"
            )
        parser.add_argument("--socket", help="Existing native Unix socket (default: local daemon)")
        parser.add_argument("--directory", help="Private directory for O2I discovery")
        parser.add_argument("--current-turn", action="store_true", help="Exclude successor turns")
        parser.add_argument(
            "--allow-steer",
            action="store_true",
            help="Permit targeted guidance on each included turn",
        )
        parser.add_argument(
            "--allow-interrupt", action="store_true", help="Permit targeted interruption"
        )
        parser.add_argument(
            "--show-mail",
            action="store_true",
            help="Allow scoped notes and print private text to this terminal",
        )


async def _mail(session):
    while True:
        message = await session.inbox.receive()
        print(json.dumps({"mail": message.id, "text": message.text}), flush=True)


async def serve(options, token):
    scopes = {"discover", "observe.status", "observe.events", "context.follow"}
    if options.allow_steer:
        scopes.add("intervene.steer")
    if options.allow_interrupt:
        scopes.add("intervene.interrupt")
    if options.show_mail:
        scopes.add("message.send")
    control = options.allow_steer or options.allow_interrupt
    directory = LocalDirectory(options.directory)
    if options.thread is not None:
        binding = Codex.attach(
            options.thread,
            socket=options.socket,
            current_turn=options.current_turn,
            control=control,
        )
        prompt = None
    else:
        if options.socket or options.current_turn:
            raise ValueError("--socket and --current-turn require --thread")
        prompt = options.launch_file.read_text(encoding="utf-8")
        binding = Codex.launch(control=control)

    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        async with binding as session:

            def ready(listener):
                print(
                    json.dumps(
                        {
                            "authority": session.authority.id,
                            "context": session.context.id,
                            "agent": session.agent.id,
                            "scopes": sorted(scopes),
                            "execution": session.turn.execution.ref.id if session.turn else None,
                        }
                    ),
                    flush=True,
                )

            mail = asyncio.create_task(_mail(session)) if options.show_mail else None
            try:
                if prompt is not None:
                    await session.start(prompt)
                await session.serve({token: Grant(scopes)}, directory=directory, ready=ready)
            finally:
                if mail:
                    mail.cancel()
                    with suppress(asyncio.CancelledError):
                        await mail
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
