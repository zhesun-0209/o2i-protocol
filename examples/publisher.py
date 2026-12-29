"""Launch with an O2I_TOKEN shared out of band with the Node.js example."""

import argparse
import asyncio
import os

from o2i import Authority, Grant, LocalDirectory, serve_local


async def main(*, invite):
    owner = Authority()
    directory = LocalDirectory()
    context = owner.context("Proofreading")
    done = asyncio.Event()

    async def handle(work, key, mode, text):
        work.report(key, "delivered")
        work.emit("format", {"bullet": "-" if text == "Use dashes." else "*"})
        work.finish()
        done.set()

    editor = owner.agent("Editor")
    inbox = owner.inbox(editor, context=context)
    work = owner.start(editor, context, handler=handle, modes=["steer"], observations=["progress"])
    work.progress("Checking the bullet style.")
    work.emit("format", {"bullet": "*"})
    action = "respond.input" if invite else "intervene.steer"
    grant = Grant(
        {"discover", "context.follow", "observe.events", "observe.status", "message.send", action}
    )
    if invite:
        work.invite("Which bullet style?", recipient=grant.subject, handler=handle)
    async with serve_local(
        owner, {os.environ.pop("O2I_TOKEN"): grant}, directory=directory
    ) as server:
        print(owner.id, directory.resolve(owner.id).path, flush=True)
        await done.wait()
        # The note stays in the inbox. Only steering or a requested answer changes the work.
        assert len(inbox.items) == 1
        await asyncio.gather(*(link.peer.wait_closed() for link in tuple(server.links)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--invite", action="store_true", help="Offer one reply without steering")
    asyncio.run(main(invite=parser.parse_args().invite))
