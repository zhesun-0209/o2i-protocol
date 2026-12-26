"""Two processes, two authorities, one full-duplex link. No LLM or network access."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile

from . import (
    Authority,
    Grant,
    LocalDirectory,
    Ref,
    RpcError,
    connect_local,
    new_token,
    serve_local,
)


def show(title, receipt):
    print(f"{title}  " + " → ".join(e["stage"] for e in receipt["evidence"]), flush=True)


async def host(directory: LocalDirectory, token: str):
    runtime = Authority()
    context = runtime.context("Weather report")
    agent = runtime.agent("Writer")
    instructions = asyncio.Queue()

    async def enqueue(execution, key, mode, text):
        instructions.put_nowait((key, text))
        execution.report(key, "acknowledged")

    draft = runtime.start(agent, context, handler=enqueue, modes=["steer"])
    draft.emit("draft", {"text": "Temperature: 68°F"})
    print(f"Writer    started before attach · {runtime.id}", flush=True)

    async def stop(execution, key, mode, text):
        execution.finish("interrupted")

    access = Grant(
        {
            "discover",
            "context.follow",
            "observe.events",
            "observe.artifacts",
            "observe.status",
            "intervene.steer",
            "intervene.interrupt",
        }
    )
    async with serve_local(
        runtime, {token: access}, directory=directory, label="Writer"
    ) as service:
        await service.connected.wait()
        link = next(iter(service.links))
        # The listening side can also initiate RPCs on this connection.
        monitor = Ref.parse((await link.resources("execution"))[0]["ref"])
        feedback = await link.steer(monitor, "Check the temperature units.")
        show("Reverse ", await link.wait_receipt(monitor, feedback["id"]))

        key, text = await instructions.get()
        draft.report(key, "delivered")
        units = "20°C" if text == "Use Celsius." else "68°F"
        draft.publish("report", f"Temperature: {units}")
        draft.finish()
        runtime.start(agent, context, handler=stop, modes=["interrupt"])
        await link.peer.wait_closed()


async def reviewer(directory: LocalDirectory, token: str, target: str):
    runtime = Authority()
    incoming = asyncio.Event()

    async def receive(execution, key, mode, text):
        print("Review   ", text, flush=True)
        execution.report(key, "delivered")
        execution.finish()
        incoming.set()

    monitor = runtime.start(runtime.agent("Reviewer"), handler=receive, modes=["steer"])
    reverse = Grant({"discover", "intervene.steer"}, {monitor.ref})
    async with connect_local(
        runtime, target, token, directory=directory, reverse=reverse
    ) as writer:
        context = Ref.parse((await writer.resources("context"))[0]["ref"])
        membership = writer.follow(context)
        draft = await anext(membership)
        print("Observe  ", (await writer.read(draft))["items"][-1]["data"]["text"], flush=True)
        await incoming.wait()
        edit = await writer.steer(draft, "Use Celsius.")
        show("Steer   ", await writer.wait_receipt(draft, edit["id"]))
        print("Artifact ", await writer.artifact(draft, "report"), flush=True)
        second = await anext(membership)
        try:
            await writer.interrupt(draft)
        except RpcError as exc:
            if exc.code != -32002:
                raise
            print(
                "Late E1   stale · E2 still " + (await writer.status(second))["state"], flush=True
            )
        else:
            raise RuntimeError("Ended execution accepted an interrupt")
        cancel = await writer.interrupt(second)
        show("Stop E2 ", await writer.wait_receipt(second, cancel["id"]))
        await membership.aclose()


async def demo():
    with tempfile.TemporaryDirectory(dir="/tmp") as path:
        directory = LocalDirectory(path)
        token = new_token()
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "o2i.demo",
            path,
            env={**os.environ, "O2I_DEMO_TOKEN": token},
        )
        try:
            async with asyncio.timeout(15):
                while not (found := directory.discover()):
                    if child.returncode is not None:
                        raise RuntimeError("Writer exited before publication")
                    await asyncio.sleep(0.02)
                await reviewer(directory, token, found[0].authority)
                if await child.wait():
                    raise RuntimeError("Writer failed")
        finally:
            if child.returncode is None:
                child.terminate()
                await child.wait()


if __name__ == "__main__":
    asyncio.run(host(LocalDirectory(sys.argv[1]), os.environ.pop("O2I_DEMO_TOKEN")))
