"""Launch with an O2I_TOKEN shared out of band with the Node.js example."""

import asyncio
import os

from o2i import Authority, Grant, LocalDirectory, serve_local


async def main():
    owner = Authority()
    directory = LocalDirectory()
    context = owner.context("Proofreading")
    done = asyncio.Event()

    async def handle(work, key, mode, text):
        work.report(key, "delivered")
        work.emit("format", {"bullet": "-" if text == "Use dashes." else "*"})
        work.finish()
        done.set()

    work = owner.start(owner.agent("Editor"), context, handler=handle, modes=["steer"])
    work.emit("format", {"bullet": "*"})
    grant = Grant({"discover", "context.follow", "observe.events", "intervene.steer"})
    async with serve_local(
        owner, {os.environ.pop("O2I_TOKEN"): grant}, directory=directory
    ) as server:
        print(owner.id, directory.resolve(owner.id).path, flush=True)
        await done.wait()
        await asyncio.gather(*(link.peer.wait_closed() for link in tuple(server.links)))


if __name__ == "__main__":
    asyncio.run(main())
