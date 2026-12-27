# 只允许回答这一次

作者询问交付格式，等待答复的同时还可以继续检查资料。如何让评审只回答这个问题，同时保留作者对当前工作的控制权？

## 谁可以发起输入

O2I 0.2 引入非阻塞邀请。执行所有者选择一位接收者，创建一条与当前执行绑定的请求。对方凭 `respond.input` 和邀请 ID 回复一次。主动追加其他指导需要独立的 `intervene.steer` 权限。

```python
from o2i import Authority, Grant

owner = Authority()
work = owner.start()
reader = Grant({"respond.input"}, resources={work.ref})


async def on_answer(execution, key, mode, text):
    execution.emit("format_selected", {"format": text})
    execution.report(key, "delivered")


request_id = work.invite(
    "Plain text or HTML?",
    recipient=reader.subject,
    handler=on_answer,
)
work.emit("progress", {"step": "checking sources"})
```

这个最小处理器把格式选择直接记为应用事件。真实模型接入时，必须等原生端在目标执行中确认输入后，才可以报告 `delivered`。

## 一次性如何生效

接收者通过 `requests.list` 找到邀请，调用 `requests.respond`。第一个有效回答消耗邀请。重复回答或者跨轮提交都会失败。如果回复已经发出却没有收到结果，可以查询 `requests.receipt`。

邀请的消耗和输入的投递有不同时间点。邀请被消费之后、输入真正进入原生回合之前，原执行可能结束。此时回复回执可以变为 `stale`，不会被自动转交给下一轮。

## 必须等待的操作

权限审批保持阻塞。原生工具确实需要用户选择时，保留原始请求与等待行为。等待只约束依赖这份决定的操作。普通通信与观察仍然可以继续。

协议约束谁能回答、能回答几次、输入能进入哪一次执行。回复内容是否超出了提问范围，需要由应用规则或后续评审判断。

## 用第二种语言核对

在[源码快照](source.md)中安装测试依赖并准备 Node.js 22 或以上版本。以下测试由 Python 发布工作、Node.js 消费请求，覆盖主动指导和一次性回复。

```sh
python -m pytest -q tests/test_node.py
```

[发布端](../../examples/publisher.py) · [独立 Node.js 对端](../../examples/peer.mjs)
