# 接入一次正在运行的执行

先运行一个不需要模型密钥的示例，再把它映射到已有的 Agent。示例使用两个本地进程和一条双向连接。

## 运行示例

在 Linux 或 macOS 上使用 Python 3.11 及以上版本。选择一个空的工作目录。安装需要访问仓库和构建依赖，运行示例只使用本机 Unix Socket。

```sh
git clone --branch v0.2.0 https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo
```

写作进程已经起草了一份气温报告。评审进程加入后读取草稿，要求改用摄氏度。写作进程同时可以沿同一条连接向评审发送输入。每个方向分别授权。

<!-- LAB -->

<!-- FLOW -->

## 从一条引用开始

在应用里，先确定哪段工作有独立的开始、结束和原生 ID，再把它注册到 Authority。以下片段演示一个只读授权。它不开放端口，也不会启动新的模型推理。

```python
from o2i import Authority, Grant

owner = Authority()
agent = owner.agent("Writer")
context = owner.context("Weather report")
draft = owner.start(agent, context)
draft.emit("draft", {"text": "68°F"})
grant = Grant(
    {"context.follow", "observe.status", "observe.events"},
    resources={context, draft.ref},
)
print(draft.ref.wire())
draft.finish()
```

`Agent` 标明谁在执行。`Context` 可以把多个执行组织到一起，方便持续发现。`Execution` 是操作真正绑定的工作。打印出的 `authority`、`kind`、`id` 共同标识这次执行。上面的授权只覆盖指定资源，下一次执行需要单独授权。

## 持续观察

通过可信渠道给调用方提供预期 Authority 和独立凭据。对端可用 `context.follow` 发现在同一组中新增的执行，再用 `execution.get` 读取快照，从快照的游标开始读取后续事件。若还需要历史，先从 `after=0` 开始读取。

每个执行有自己的顺序号。收到 `-32005` 说明早期事件已不在保留窗口内。先标注缺口，再取快照或明确从可用位置继续。不能把不同执行的序号拼成全局时间线。

## 接入原生 Harness

| 原生边界 | 观察 | 能承诺的控制 |
| --- | --- | --- |
| Codex 已标识的 Turn | 生命周期和脱敏活动 | 提供原生 RPC 后支持定向指导与打断 |
| Claude SDK 单次响应 | 响应生命周期 | 仅独占的单响应客户端可声明打断 |
| 自研执行器 | 发布者选择的事件 | 在生效时验证原执行，无法验证的模式保持关闭 |

从[适配器说明](../../docs/adapters.md)接入原生通知。对端只需持有获准的引用与操作权限。记忆、任务启动、调度和验收留给应用。

## 选择下一步

要部署两个独立进程，阅读[本机发现](../../docs/discovery.md)和[跨机连接](../../docs/tls.md)。要实现其他语言的绑定，从[规范、消息结构和测试向量](source.md)开始。
