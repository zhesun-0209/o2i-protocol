"""Meeting narrative for the public O2I protocol. No application data."""

from kit.talk import brief, chapter, chart_pair, flow, layers, matrix, points, replay


def overview(zh):
    def t(cn, en):
        return cn if zh else en

    def ref(title, href):
        return f'<a href="{href}">{title}</a>'

    chapters = []
    architecture = layers(
        [
            (
                t("应用", "Application"),
                t("协作方与任务方", "Collaborating apps"),
                t(
                    "决定要做什么、何时介入、是否验收。",
                    "Choose goals, when to act and when to accept.",
                ),
                "Task · Policy",
            ),
            (
                t("通用协议", "Protocol"),
                "O2I",
                t(
                    "指定哪次执行、谁能观察或介入、结果如何确认。",
                    "Address the execution, enforce grants and return evidence.",
                ),
                "Execution · Receipt",
            ),
            (
                t("执行适配", "Binding"),
                t("原生 Harness", "Native harness"),
                t(
                    "把引用绑定到真实回合或独占响应，检查操作能否生效。",
                    "Bind the reference to an exact turn or an exclusive response.",
                ),
                "Codex · Claude",
            ),
            (
                t("基础设施", "Infrastructure"),
                t("进程与沙盒", "Runtime"),
                t(
                    "负责模型推理、工具进程、文件系统和隔离。",
                    "Run inference, processes and the isolated workspace.",
                ),
                "Model · Sandbox",
            ),
        ]
    )
    context = flow(
        t("审阅者", "Reviewer"),
        t("写作 Agent", "Writer"),
        [
            ("left", t("发现第一轮正在写报告", "Find a draft in progress"), "E1 · active"),
            ("left", t("第一轮交付，第二轮已开始", "A new turn begins"), "E2 · active"),
            (
                "right",
                t("迟到的打断仍然指向第一轮", "A late stop still targets E1"),
                "interrupt(E1)",
            ),
            ("left", t("拒绝旧操作，第二轮继续", "Reject the stale action"), "−32002 · E2 active"),
        ],
        t(
            "同一个 Context 有两次执行。请求中的目标不会随当前回合变化。",
            "Two executions share a context. The request keeps its target.",
        ),
    )
    protocols = [
        [
            ref("MCP", "https://modelcontextprotocol.io/docs/learn/architecture"),
            t("工具与资源", "Tools and resources"),
            "<code>tools/call</code>",
            t(
                "把读取能力交给 Agent。工具返回后，还需另查对端是否收到指导。",
                "Expose a reader. A tool result alone cannot establish peer delivery.",
            ),
        ],
        [
            ref("A2A", "https://a2a-protocol.org/latest/specification/"),
            t("委派任务", "Delegated task"),
            "<code>CancelTask</code>",
            t(
                "可以撤销一项任务。一项委派若跨两轮，停掉第一轮和取消整项委派是两个请求。",
                "Cancel a task. If it spans two turns, stopping the first turn has a different scope.",
            ),
        ],
        [
            ref("ACP", "https://agentclientprotocol.com/protocol/v1/prompt-turn"),
            t("编辑器发起的回合", "Editor prompt turn"),
            "<code>session/cancel</code>",
            t(
                "客户端请求取消当前回合，在原 prompt 上核对终态。迟到操作要保留原目标。",
                "Cancel the current turn and verify the original prompt result. Keep the target across delays.",
            ),
        ],
        [
            ref("AHP", "https://microsoft.github.io/agent-host-protocol/guide/actions.html"),
            t("多端共享会话状态", "Shared session state"),
            "<code>chat/turnCancelled</code>",
            t(
                "多个客户端同步动作，也可取消回合。O2I 可只授予一个执行的操作权和回执。",
                "Clients synchronize actions and can cancel turns. O2I can grant access to a single execution and its receipt.",
            ),
        ],
        [
            ref(
                "MACP 2.0", "https://github.com/multiagentcognition/macp/blob/main/spec/MACP-2.0.md"
            ),
            t("消息与收件箱", "Envelope and inbox"),
            "<code>priority: interrupt</code>",
            t(
                "高优先级消息争取更早交付。O2I 的 interrupt 只请求终止，不携带新消息。",
                "Priority can bring delivery forward. O2I interrupt requests termination and carries no message.",
            ),
        ],
        [
            ref("AG-UI", "https://docs.ag-ui.com/concepts/events"),
            t("前端运行事件", "UI run events"),
            "<code>RunStarted</code>",
            t(
                "前端据此显示进度。可见的界面更新与模型收到输入要分别取证。",
                "Render progress. UI visibility and model input need separate evidence.",
            ),
        ],
    ]
    chapters.append(
        chapter(
            "landscape",
            t("经典协议", "Related protocols"),
            t("点下“停止”时，停的是什么？", "What does a stop button stop?"),
            t(
                "从工具、任务、回合到消息，先看六种设计各自管理什么。只有分清控制对象，才能判断两个操作能否互换。",
                "Six interfaces manage different objects. A user action may cancel a task, end a turn or bring a message forward.",
            ),
            matrix(
                [
                    t("协议", "Protocol"),
                    t("核心对象", "Object"),
                    t("代表接口", "Primitive"),
                    t("对这次操作的启示", "What this means for the operation"),
                ],
                protocols,
                "compare",
            ),
            t(
                "协议名链接到原始文档。这里比较各自的设计中心，允许能力重叠。O2I 独立定义接口，不依赖 A2A 扩展。",
                "Protocol names link to primary sources. Their scopes overlap. O2I defines an independent contract without requiring an A2A extension.",
            ),
        )
    )
    chapters.append(
        chapter(
            "boundary",
            t("为什么需要 O2I", "Design rationale"),
            t(
                "一个任务有两轮工作，任务 ID 还够用吗？",
                "When a task spans two turns, which ID survives?",
            ),
            t(
                "设想一项持续的代码审查。首轮分析旧提交，第二轮分析新提交。审阅者希望放弃旧分析，保留整项任务。",
                "Consider an ongoing code review. E1 examines an old commit and E2 a new one. The reviewer wants to discard only the old analysis.",
            ),
            chart_pair(
                flow(
                    t("审阅端", "Reviewer"),
                    t("执行端", "Host"),
                    [
                        ("left", t("审阅者看到旧提交", "Review old commit"), "T · E1"),
                        ("left", t("新提交触发新分析", "New revision starts"), "T · E2"),
                        ("right", t("只停止旧分析", "Stop old analysis"), "target = E1"),
                        ("left", t("旧分析已经完成", "Old work is over"), "stale"),
                    ],
                    t(
                        "设计场景。任务 T 未被撤销，E2 仍可产生评审意见。",
                        "Illustrative case. Task T remains open and E2 can deliver.",
                    ),
                ),
                points(
                    [
                        (
                            t("任务层", "Task"),
                            t(
                                "A2A 可以管理委派 T。若只想停掉旧分析，应用需要标出更小的作用范围。",
                                "A2A can manage delegation T. Stopping only the old analysis requires a narrower scope.",
                            ),
                        ),
                        (
                            t("会话层", "Session"),
                            t(
                                "AHP 可同步客户端状态，ACP 有原生取消语义。桥接仍需确认执行端实际会停掉哪一轮。",
                                "AHP synchronizes client state. ACP specifies turn cancellation. A bridge must verify which turn actually stops.",
                            ),
                        ),
                        (
                            t("执行层", "Execution"),
                            t(
                                "O2I 要求把观察时的 E1 引用保留到生效时。晚到就拒绝，无法保证就不开放该能力。",
                                "O2I carries the observed E1 reference to the point of effect. Reject stale input. Omit a mode if enforcement is unavailable.",
                            ),
                        ),
                    ]
                ),
            ),
            t(
                "应用可以复用已有任务或会话协议。O2I 只要求执行引用、权限与可核对的回执，不强制传输或调度拓扑。",
                "Existing task and session protocols can coexist. O2I defines target, grant and receipt semantics without dictating a central scheduler.",
            ),
        )
    )
    chapters.append(
        chapter(
            "position",
            t("架构位置", "Architecture"),
            t("O2I 在应用策略与原生执行之间", "Where O2I sits"),
            t(
                "对评测框架，它是底层交互协议。对 Codex 和 Claude Code，它提供统一的上层抽象，实际控制能力取决于原生接口。",
                "Applications use one execution contract. Adapters remain responsible for enforcing it in the native runtime.",
            ),
            architecture,
            t(
                "传输与语义分开。同一宿主可直接调用 SDK，独立进程可用双向 JSON-RPC。双方分别授权，无须部署中心调度器。",
                "Keep transport separate. Use in-process SDK calls or duplex JSON-RPC. Grants are directional. No central scheduler is required.",
            ),
        )
    )
    identity = f"""<div class="identity"><div class="headrow"><b>Authority</b><span>{t("命名、鉴权、报告状态", "Names, grants and status")}</span></div>
    <div class="group"><p>Context <span>· {t("发现与持续订阅", "Discovery and following")}</span></p>
    <div class="objects"><div><small>Writer</small><strong>E1</strong><code>completed</code></div>
    <div class="live"><small>Writer</small><strong>E2</strong><code>active</code></div>
    <div><small>Checker</small><strong>E3</strong><code>active</code></div></div></div>
    <div class="address"><code>authority / execution / E2</code>
    <small>{t("示意缩写，线上引用为 authority、kind、id 三字段。", "Shorthand for the three wire fields authority, kind and id.")}</small></div></div>"""
    chapters.append(
        chapter(
            "model",
            t("我们的设计", "Our design"),
            t("每次执行，都有独立的地址", "Give each execution an address"),
            t(
                "一次 Execution 有稳定身份和终点。它可以是一个 Codex 回合，内部包含多次模型请求和工具调用。",
                "An execution has a stable identity and an end. A Codex turn can contain many model requests and tool calls.",
            ),
            chart_pair(
                identity,
                points(
                    [
                        (
                            "Agent",
                            t(
                                "谁在工作。同一个 Agent 可以跨上下文工作。",
                                "Who is working. An agent can span contexts.",
                            ),
                        ),
                        (
                            "Context",
                            t(
                                "哪些执行属于一组。可容纳并行工作，不共享记忆或权限。",
                                "Which executions belong together. Parallel work can retain separate memory and grants.",
                            ),
                        ),
                        (
                            "Execution",
                            t(
                                "操作影响哪一次工作。进入完成、中断或失败终态后，新工作获得新引用。",
                                "Which work is affected. New work gets a fresh reference after completion, interruption or failure.",
                            ),
                        ),
                        (
                            "Authority",
                            t(
                                "谁对资源状态负责。Endpoint 给出连接路线，凭据与授权另行核验。",
                                "Who owns the state. An endpoint provides a route. Credentials and grants are separate.",
                            ),
                        ),
                    ]
                ),
            ),
            t(
                "协议允许省略 Agent 和 Context。图中为分组示例，判断操作目标只依赖完整的执行引用。",
                "Agent and Context are optional associations. The full execution reference identifies the target.",
            ),
        )
    )
    chapters.append(
        chapter(
            "contract",
            t("权限与动作", "Operations"),
            t(
                "观察、受邀回答和主动介入分别授权",
                "Observation, reply and intervention have different grants",
            ),
            t(
                "同样一段文本可以来自一次提问，也可以是主动纠正。授权取决于谁发起了这次交互。",
                "A question can invite text, or a reviewer can initiate a correction. Authorization depends on who opened the interaction.",
            ),
            matrix(
                [t("意图", "Intent"), t("协议入口", "Method"), t("操作边界", "Boundary")],
                [
                    [
                        t("观察", "Observe"),
                        "<code>execution.get · events.read</code>",
                        t(
                            "只返回获准状态与事件，游标属于指定执行。观察权限不授予写入。",
                            "Read permitted state and events with a per-execution cursor. No write grant follows.",
                        ),
                    ],
                    [
                        t("回答", "Respond"),
                        "<code>requests.respond</code>",
                        t(
                            "非阻塞邀请只接受指定参与者的一次回应。执行结束即失效。",
                            "A nonblocking invitation permits one reply from the designated peer until the execution ends.",
                        ),
                    ],
                    [
                        t("指导", "Steer"),
                        "<code>intervention.submit · steer</code>",
                        t(
                            "向指定的活跃执行补充文本。执行端在生效时再次核对目标。",
                            "Offer text to one active execution. Enforce its identity at the point of effect.",
                        ),
                    ],
                    [
                        t("打断", "Interrupt"),
                        "<code>intervention.submit · interrupt</code>",
                        t(
                            "请求结束该执行。没有附带文本、回滚或自动重启。",
                            "Request termination. No payload, rollback or automatic restart.",
                        ),
                    ],
                    [
                        t("查回执", "Inspect"),
                        "<code>intervention.get</code>",
                        t(
                            "用执行引用和原操作 ID 查询。相同请求可以取回原回执，改写内容会冲突。",
                            "Reuse the target and operation ID. An identical retry retrieves its receipt. Changed payloads conflict.",
                        ),
                    ],
                ],
            ),
            t(
                "原生审批要求保留等待。O2I 不定义任务的启动、全局暂停、评测预算或最终分数。",
                "A protected operation still waits for native approval. Launch, global pause, budgets and grades belong to the application.",
            ),
        )
    )
    demo = [
        [
            t("加入", "Join"),
            "context.follow · events.read",
            "E1  active\nDraft: 68°F",
            t("作者已经开始工作", "Work is already in flight"),
            t(
                "评审加入 Context，取得 E1 引用并读取草稿。作者也沿同一连接请求评审检查单位。",
                "The reviewer joins the context and reads E1. The writer can also call back over the same connection.",
            ),
        ],
        [
            t("指导 E1", "Steer E1"),
            "intervention.submit",
            "steer(E1, 'Use Celsius.')\naccepted · acknowledged · delivered",
            t("只改变第一轮的输入", "Input is bound to E1"),
            t(
                "原生确认与输入回显分别记录。此时仍要检查产物才能判断是否照做。",
                "The receipt records acknowledgment and delivery. Inspect the output to establish compliance.",
            ),
        ],
        [
            t("读交付", "Check artifact"),
            "artifacts.read · context.follow",
            "report: 20°C\nE1  completed\nE2  active",
            t("交付与回执分别核对", "Verify the actual report"),
            t(
                "发布的报告显示摄氏度。评审等到同一 Context 确实出现 E2，才发出下一条操作。",
                "The report uses Celsius. The reviewer waits for E2 in the same context before sending a new operation.",
            ),
        ],
        [
            t("打断旧轮", "Stop old E1"),
            "interrupt(E1)",
            "-32002  stale\nE2      active",
            t("迟到的请求被拒绝", "The stale request fails"),
            t(
                "目标仍是已结束的 E1。服务端没有把“打断上一轮”改成“打断现在这轮”。",
                "E1 is terminal. The host rejects this request and leaves the successor untouched.",
            ),
        ],
        [
            t("改指 E2", "Target E2"),
            "interrupt(E2)",
            "accepted · interrupted\nE2  interrupted",
            t("新指令需要新目标", "A fresh target for a new decision"),
            t(
                "评审明确选择 E2，并收到它的中断终态。是否开启下一轮仍由应用决定。",
                "The reviewer explicitly targets E2 and receives a terminal result. The application owns any restart.",
            ),
        ],
    ]
    chapters.append(
        chapter(
            "case",
            t("案例回放", "Case replay"),
            t(
                "第一轮改完单位，旧指令还会影响第二轮吗？",
                "Can the second draft survive a late stop?",
            ),
            t(
                "真实双进程示例的五步回放。写作方先启动，评审随后加入。处理逻辑固定，不调用大模型。",
                "Replay the verified two-process demo. The writer starts first. Deterministic handlers need no model.",
            ),
            replay(demo, t("示例步骤", "Example step")),
            t("用", "Use ")
            + ref(t("本地复现指南", "the local guide"), "guide.html")
            + t("运行 ", " to run ")
            + "<code>o2i demo</code> · "
            + ref(t("核对跨轮竞态", "Inspect the race"), "late-interrupt.html"),
        )
    )
    chapters.append(
        chapter(
            "evidence",
            t("回执边界", "Receipts"),
            t("接口成功，到底证明了哪一步？", "What can a receipt prove?"),
            t(
                "回执按确有证据的阶段推进。没有观测到的阶段可以缺席，回显也可能先于原生确认到达。",
                "Only witnessed stages belong in a receipt. A native echo may arrive before an acknowledgment.",
            ),
            points(
                [
                    (
                        "accepted",
                        t(
                            "Authority 接纳了本次定向请求。",
                            "The authority admits this operation on this target.",
                        ),
                    ),
                    (
                        "acknowledged",
                        t(
                            "原生运行时确认请求。仅写入传输通道还不够。",
                            "The native runtime acknowledged the request. A transport write is insufficient.",
                        ),
                    ),
                    (
                        "delivered",
                        t(
                            "目标执行回显或消费了匹配输入。",
                            "The execution echoed or consumed the matching input.",
                        ),
                    ),
                    (
                        "model_visible",
                        t(
                            "受信观察者看到输入进入该轮模型请求。缺这层证据时，保留未知。",
                            "A trusted witness observed inclusion in the model request for this turn. Leave it unknown without direct evidence.",
                        ),
                    ),
                    (
                        t("建议是否落实", "Did work change?"),
                        t(
                            "应用需要检查新的报告。示例中读取到 20°C，才有了修改单位的证据。",
                            "Read the report. The 20°C artifact is evidence of the requested change.",
                        ),
                    ),
                ]
            ),
            ref(t("原生 CLI 验证方法", "Native CLI probes"), "receipts.html")
            + t(
                " · 打断另看 interrupted 终态。外部工具进程和已写入文件需独立核查。",
                " · An interrupt requires terminal evidence. External processes and written files need separate checks.",
            ),
        )
    )
    chapters.append(
        chapter(
            "adoption",
            t("接入判断", "Adoption"),
            t("接入新 Harness，先证明它能守住执行边界", "Which controls can an adapter promise?"),
            t(
                "先接只读观察，再逐项开放有原生保证的操作。应用可以用同一套引用做审阅、协作或过程评测。",
                "Start with observation. Enable each control only when the adapter can enforce it. Applications can use the same contract for review, collaboration or evaluation.",
            ),
            matrix(
                [
                    t("执行端", "Adapter"),
                    t("原生能力", "Native binding"),
                    t("接入策略", "Decision"),
                ],
                [
                    [
                        "Codex",
                        "<code>expectedTurnId</code> · <code>turn/interrupt</code>",
                        t(
                            "已绑定精确回合时，可开放定向指导和打断。",
                            "Expose steering and interruption on an identified turn.",
                        ),
                    ],
                    [
                        "Claude SDK",
                        t("单次响应或持久客户端", "One response or a persistent client"),
                        t(
                            "参考适配器仅在独占单响应时支持打断。持久流追加可能跨轮，关闭精确定向。",
                            "Interrupt only on an exclusive single-response client. Persistent writes may cross turns. Omit exact steering.",
                        ),
                    ],
                    [
                        t("自研执行器", "Custom runner"),
                        t("精确目标检查或排他句柄", "Native target check or exclusive handle"),
                        t(
                            "缺少两者时只开放可核实能力。过期请求绝不转投下一轮。",
                            "Without either, expose only verifiable operations. Never redirect stale input.",
                        ),
                    ],
                ],
            ),
            t(
                "复现基线 · 线协议 0.2，发布标签 v0.2.0，工程快照 2bb2758。",
                "Reproduction · wire 0.2, release v0.2.0, source 2bb2758. ",
            )
            + ref(t("规范与实现索引", "Specification and source"), "source.html"),
        )
    )
    return brief(
        "O2I",
        zh,
        "O2I 0.2  /  Observation-to-Intervention Protocol",
        t(
            "同一项任务，<br>该停掉<span>哪一轮？</span>",
            "One task.<br><span>Which turn stops?</span>",
        ),
        t(
            "O2I 让获授权的参与者中途加入，观察正在进行的工作，只向指定的执行发出指导或打断。上一轮的指令晚到了，下一轮仍然继续。",
            "O2I lets an authorized participant join work in progress and act on one execution. A late stop for the first turn leaves the second one running.",
        ),
        context,
        chapters,
    )
