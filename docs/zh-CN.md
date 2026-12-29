# O2I · Observation-to-Intervention Protocol

[0.3 规范](../spec/README.md) · [Reviewer](reviewer.md) · [架构](architecture.md) · [中英文开发者网站](../website/README.md) · [适配指南](adapter-guide.md)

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
o2i check --adapter reference
```

写作方先完成 68°F 的草稿，审阅方随后接入并要求改成摄氏度。写作方也能通过同一条连接向审阅方发出请求。演示最后会分别尝试中断已结束的 E1 和仍在执行的 E2。

## 协议边界

| 概念 | 含义 |
| --- | --- |
| Authority | 管理资源身份、解析引用和确认状态的逻辑主体。默认每个适配器可独立运行，应用也可以统一托管多个适配器。 |
| Agent | 工作由谁执行，可选。 |
| Context | 对 Execution 分组，支持发现、持续订阅和限定收件范围。允许多 Agent 和并行执行，记忆由各自的 Harness 管理。 |
| Execution | 一次有独立身份和生命周期的工作。可以有多次模型请求和工具调用。 |
| Observation | 在授权范围内获取状态、事件和显式公开的产物。 |
| Message | 发给指定 Agent 的信件，可限定到一个 Context。收件本身不影响正在运行的工作。 |
| Intervention | 精确指向一次执行的 `steer` 或 `interrupt`。 |

同机进程可以使用 `o2i discover` 查看当前用户私有目录里的候选地址。跨机器使用显式配置的 TLS 端点。发现结果只用于寻找连接，访问凭据需要单独分发。双方在同一条连接上独立授权，无须注册中心。

回执区分协议接受、原生运行时确认、输入回显和模型可见。仅凭回显无法断言模型已经看见或采纳指导。连接断开也无法证明执行失败。

v0.3 要求双方使用相同的协议版本。升级时请同步更新双方，旧版客户端不能直接连接新版宿主。参考实现采用内存状态。进程重启会分配新的 Authority ID。Codex 支持精确轮次的指导和中断。Claude Code 默认只读，独占单次响应的客户端可以中断。由于其排队输入可能跨轮，适配器不声明 `steer`。

[正式规范](../spec/README.md) · [Python SDK](python.md) · [发现机制](discovery.md) · [原生适配](adapters.md) · [部署边界](../SECURITY.md)

## 用同一个 Reviewer 观察不同的 Harness

从执行快照读取支持的观察类别、当前可用的介入权限和事件游标。操作可以只报告已证实的阶段。发起调用、真正开始和结束分别对应 `operation.requested`、`operation.started`、`operation.ended`。公开进度 `progress.updated` 是 Agent 的陈述，不能证明操作已经成功。

命令行 `o2i review` 默认只观察。使用 `--steer` 允许 Reviewer 对仍然有效的失败给出一次指导，宿主仍需授权。使用 `--notify` 指定收件人，无法定向指导时可投递普通消息。两种方式都不会绕过审批。详见[接入说明](reviewer.md)。

| 同一个 Reviewer 遇到工具失败 | 触发行为 |
|---|---|
| Codex，已授权同轮指导 | 通过原回合 ID 定向发送，核对输入回显，必要时单独核对模型请求 |
| Claude Code，未提供精确定向能力，已配置收件人 | 发到该 Agent 的收件箱，原执行继续 |
| [OpenAI Agents SDK](agents.md)，每次运行独享输入队列 | 指导进入指定队列。确认入队后，仍需单独验证模型是否看见 |
| [LangGraph](langgraph.md)，本地图执行 | 可观察并行节点，允许向指定收件人发信。Agent Server 可额外按线程和运行 ID 请求中断 |
| 工具被拒绝、观察权限不足或信息已过期 | 不自动指导 |

宿主用 `authority.inbox(agent, context=context)` 为特定收件人启用一个分区。收件人可以主动读信。若要向正在执行的回合注入消息，仍需检查原发送者与当前授权，并锁定唯一目标。多个并行执行不能各自投递一份，旧目标结束也不改投。详见[通信与转发](python.md)。

一项[真实模型实验](field-notes.md)检验了两种含义相反的失败。同样是工具拒绝一份报告，任务可能要求修正报告，也可能要求确认校验器能正确拒绝。修复私有推理标记导致的过期误判后，两轮共 20 次运行中，8 次需要纠正时都发出了建议，8 次预期拒绝都保持沉默，4 次正常校验没有调用审阅模型。4 条 Codex 指导出现在原回合的后续模型输入中，4 条 Claude Code 消息只进入了收件箱。这组实验只验证路由与证据。

接入其他宿主时，先读[兼容性矩阵](compatibility.md#tested-runtimes)，再运行[独立检查器](conformance.md)。检查器将未验证的原生行为单独列出。

## 非阻塞问答

`execution.invite` 立即返回，绑定当前 Execution 和指定的回复者。获授权的一方通过 `requests.respond` 回复一次，执行结束后机会失效。`requests.receipt` 查询真实投递证据。只有回答问题权限的参与者无法任意插话。原生审批继续等待决策，普通文本不能替代审批。查询待回答问题时，可以分页或长轮询，审批优先。

[Python 与 Node.js 互通示例](python.md#two-languages)默认演示指导。给发布端加上 `--invite`，Node.js 端就只能回答一次。它会检查重复回答是否失效，并查询原请求的回执。

[原生 CLI 测试](adapters.md#reproduce-the-integration-checks)使用本地模拟服务。Codex 测试为每条输入生成唯一标记，核对请求中的线程、回合及用户输入后才报告 `model_visible`。Claude Code 测试在第一条响应结束前写入第二条消息，两条消息都收到回显，但第二条由下个回合消费。因此持久流不开放同轮指导和同轮回答。
