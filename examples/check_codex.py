"""Exercise the Codex adapter with a local RPC fixture. No CLI or model required."""

from contextlib import asynccontextmanager
from uuid import uuid4

from o2i.adapters import CodexTurn


@asynccontextmanager
async def bind(owner, agent, context, calls):
    thread, turn = "test-thread", str(uuid4())

    async def rpc(method, params):
        if params["threadId"] != thread:
            raise ValueError("Unexpected thread")
        if method == "turn/steer" and params["expectedTurnId"] == turn:
            calls.append((binding.execution.ref, "steer", params["input"][0]["text"]))
            binding.notify(
                "item/completed",
                {
                    "threadId": thread,
                    "turnId": turn,
                    "item": {"type": "userMessage", "clientId": params["clientUserMessageId"]},
                },
            )
            return {"turnId": turn}
        if method == "turn/interrupt" and params["turnId"] == turn:
            calls.append((binding.execution.ref, "interrupt", None))
            binding.notify(
                "turn/completed",
                {
                    "threadId": thread,
                    "turn": {"id": turn, "status": "interrupted"},
                },
            )
            return {}
        raise ValueError("Unexpected operation or target")

    binding = CodexTurn(
        owner, agent=agent, context=context, thread_id=thread, turn_id=turn, rpc=rpc
    )
    yield binding.execution
