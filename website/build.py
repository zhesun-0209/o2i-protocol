"""Build from this folder with Python 3.11+ and Markdown 3.9."""

import tomllib
from pathlib import Path

from kit.render import publish

ROOT = Path(__file__).resolve().parent
version = tomllib.loads((ROOT.parent / "pyproject.toml").read_text())["project"]["version"]
wire = ".".join(version.split(".")[:2])
if wire != "0.2" or wire not in (ROOT.parent / "spec/README.md").read_text().splitlines()[0]:
    raise SystemExit("Review protocol examples before changing the wire version.")
notes = ["late-interrupt", "receipts", "one-reply", "boundaries"]
site = {
    "name": "O2I",
    "shape": "relay",
    "revision": f"SDK {version} / wire {wire}",
    "sha": "2bb2758849313a2ac47aed4ac0b03fe8147683da",
    "references": {
        "release": "v0.2.0",
        "release_commit": "df71082236c463b03b0a8965303e77a9fb6464eb",
    },
    "notes": notes,
    "dates": dict.fromkeys(notes, "2026-12-28"),
    "color": "#1649ea",
    "repo": "https://github.com/zhesun-0209/o2i-protocol",
    "logo": """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">
    <g fill="none" stroke="#1649ea" stroke-width="3.5" transform="rotate(-32 20 20)">
    <ellipse cx="20" cy="13" rx="14" ry="8"/><ellipse cx="20" cy="20" rx="14" ry="8"/>
    <ellipse cx="20" cy="27" rx="14" ry="8"/></g></svg>""",
}
common = dict(
    label="Observation-to-Intervention Protocol  /  " + wire,
    trace="o2i demo",
    type="Engineering journal",
)
site["texts"] = {
    "zh": dict(
        common,
        flow=[
            "Reviewer",
            "Writer",
            "一次连接上的定向操作。最后一条指令仍然绑定 E1。",
            ("back", "E1 已开始，返回草稿 68°F"),
            ("forward", "对 E1 发送指导"),
            ("back", "交付报告 20°C，E1 结束"),
            ("back", "同一 Context 出现 E2"),
            ("forward", "请求打断 E1"),
            ("back", "拒绝旧请求，E2 继续"),
        ],
        receipt="执行回执",
        headline="观察进展，介入指定回合。",
        subhead="Agent 已经开始工作，你仍可以查看进展、补充指令或请求停止。O2I 把每次操作绑定到指定的执行，防止迟到的指令影响下一轮。",
        cta="运行本地示例",
        second="查看交互过程",
        alt="蓝色闭合线束交织成三个回环，表示可独立寻址的执行。",
        plot=["O2I   /   Execution", "Protocol 0.2"],
        labtitle="迟到的打断会停掉下一轮吗？",
        question="写作 Agent 在 E1 中起草天气报告，随后进入 E2。切换下方操作，查看双进程示例的实际回执。页面使用已验证的记录，不连接模型。",
        more="读懂跨轮竞态",
        read="协议工程笔记",
        journal="从一个可复现的交互开始，检查协议做出了什么保证，以及如何在原生 Harness 中验证它。",
        categories=dict(zip(notes, ["执行边界", "回执证据", "异步通信", "协议设计"], strict=True)),
        footer="开放协议与 Python 参考实现 · MIT",
        cases=[
            [
                "指导 E1",
                "E1   steer   “Use Celsius.”\n     accepted → acknowledged → delivered\n     Temperature: 20°C",
                "报告从 68°F 改成 20°C",
                "投递回执说明这一轮收到了输入。读取发布的报告，才能确认单位确实改了。",
            ],
            [
                "打断旧的 E1",
                "E1   completed\nE1   interrupt   -32002  stale\nE2   active",
                "E2 继续工作",
                "E1 已经结束。即使两轮共用一个 Context，发给 E1 的新操作也会过期。",
            ],
            [
                "打断当前 E2",
                "E2   interrupt\n     accepted → interrupted\nE2   interrupted",
                "只有 E2 被打断",
                "示例明确使用 E2 的引用。这里确认的是执行终态，外部进程是否退出需要单独验证。",
            ],
        ],
    ),
    "en": dict(
        common,
        flow=[
            "Reviewer",
            "Writer",
            "One connection. The last interrupt keeps E1 as its target.",
            ("back", "E1 is active · Draft at 68°F"),
            ("forward", "Steer E1"),
            ("back", "Report at 20°C · E1 ends"),
            ("back", "E2 appears in the context"),
            ("forward", "Interrupt E1"),
            ("back", "Stale · E2 stays active"),
        ],
        receipt="Execution receipt",
        headline="Follow live work. Steer one execution.",
        subhead="Join an agent already at work. Inspect authorized events, offer guidance or request a stop. Every action keeps its original target even when the next turn starts.",
        cta="Run the demo",
        second="Explore the trace",
        alt="Three intertwined loops drawn in blue, illustrating individually addressable executions.",
        plot=["O2I   /   Execution", "Protocol 0.2"],
        labtitle="Can a late interrupt stop the next turn?",
        question="A writer drafts a weather report in E1 and moves on to E2. Explore the recorded results of the two-process demo. No model runs in this page.",
        more="Examine the race",
        read="Engineering notes",
        journal="Small, reproducible exchanges that show what an adapter must prove and where the protocol's guarantees end.",
        categories=dict(
            zip(notes, ["Execution", "Evidence", "Messaging", "Protocol design"], strict=True)
        ),
        footer="Open protocol and Python reference SDK · MIT",
        cases=[
            [
                "Steer E1",
                "E1   steer   “Use Celsius.”\n     accepted → acknowledged → delivered\n     Temperature: 20°C",
                "The draft changes from 68°F to 20°C",
                "The echo confirms delivery. Reading the published report shows whether the writer actually changed units.",
            ],
            [
                "Stop old E1",
                "E1   completed\nE1   interrupt   -32002  stale\nE2   active",
                "E2 keeps running",
                "E1 ended. A new operation on E1 expires even when the next execution belongs to the same context.",
            ],
            [
                "Stop live E2",
                "E2   interrupt\n     accepted → interrupted\nE2   interrupted",
                "Only E2 is interrupted",
                "This operation explicitly targets E2. The receipt confirms the execution's terminal state. Check any external process separately.",
            ],
        ],
    ),
}
publish(site)
