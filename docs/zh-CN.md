# O2I · Observation-to-Intervention Protocol

[入门指南](../website/zh/guide.md) · [协议工程笔记](../website/README.md) · [版本与实现](../website/zh/source.md)

O2I 让获授权的参与者接入一个已经开始工作的 Agent，观察执行过程，并向特定的一次执行发送指导或中断请求。

如果你观察的是 E1，等你作出判断时它已经结束，E2 正在运行，针对 E1 的介入会返回 `stale`。E2 继续工作。这个约束由运行端负责保证。

## 一分钟体验

在 Linux 或 macOS 上用 Python 3.11 及以上版本运行。演示启动两个真实进程，使用确定性的本地处理逻辑，无需模型密钥。

```sh
git clone https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo
```

写作方先完成 68°F 的草稿，审阅方随后接入并要求改成摄氏度。写作方也能通过同一条连接向审阅方发出请求。演示最后会分别尝试中断已结束的 E1 和仍在执行的 E2。

## 协议边界

| 概念 | 含义 |
| --- | --- |
| Authority | 管理资源身份、解析引用和确认状态的逻辑主体。默认每个适配器可独立运行，应用也可以统一托管多个适配器。 |
| Agent | 工作由谁执行，可选。 |
| Context | 只承担 Execution 的分组、发现和持续订阅。允许多 Agent 和并行执行，记忆由各自的 Harness 管理。 |
| Execution | 一次有独立身份和生命周期的工作。可以有多次模型请求和工具调用。 |
| Observation | 在授权范围内获取状态、事件和显式公开的产物。 |
| Intervention | 精确指向一次执行的 `steer` 或 `interrupt`。 |

同机进程可以使用 `o2i discover` 查看当前用户私有目录里的候选地址。跨机器使用显式配置的 TLS 端点。发现结果只用于寻找连接，访问凭据需要单独分发。双方在同一条连接上独立授权，无须注册中心。

回执区分协议接受、原生运行时确认、输入回显和模型可见。仅凭回显无法断言模型已经看见或采纳指导。连接断开也无法证明执行失败。

v0.2 采用内存状态。进程重启会分配新的 Authority ID。Codex 支持精确轮次的指导和中断。Claude Code 默认只读，独占单次响应的客户端可以中断。由于其排队输入可能跨轮，适配器不声明 `steer`。

[正式规范](../spec/README.md) · [Python SDK](python.md) · [发现机制](discovery.md) · [原生适配](adapters.md) · [部署边界](../SECURITY.md)

## 非阻塞问答

`execution.invite` 立即返回，绑定当前 Execution 和指定的回复者。获授权的一方通过 `requests.respond` 回复一次，执行结束后机会失效。`requests.receipt` 查询真实投递证据。只有获邀回复权的参与者无法任意插话。原生审批继续等待决策，普通文本不能替代审批。0.2 新增必填的 `blocking` 标记，通信双方需同步升级。

[Python 与 Node.js 互通示例](python.md#two-languages)默认演示指导。给发布端加上 `--invite`，Node.js 端就只能回答一次。它会检查重复回答是否失效，并查询原请求的回执。

[原生 CLI 测试](adapters.md#reproduce-the-integration-checks)使用本地模拟服务。Codex 测试为每条输入生成唯一标记，核对请求中的线程、回合及用户输入后才报告 `model_visible`。Claude Code 测试在第一条响应结束前写入第二条消息，两条消息都收到回显，但第二条由下个回合消费。因此持久流不开放同轮指导和获邀回复。
