"""Bilingual developer landing page. The archive has its own version and renderer."""

import shutil
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
SDK = "v0.3.1"


def diagram(t):
    """The same execution address travels down the read path and up the write path."""
    return f"""
    <svg class="diagram" viewBox="0 0 500 340" role="img" aria-labelledby="diagram-title">
      <title id="diagram-title">{t("An independent reviewer reads events from E1. Optional guidance targets E1 alone.", "独立审阅者读取 E1 的事件。若需介入，指导只发给 E1。")}</title>
      <defs>
        <pattern id="dots" width="12" height="12" patternUnits="userSpaceOnUse">
          <circle cx="6" cy="6" r=".85" fill="#c5d1eb"/>
        </pattern>
      </defs>
      <rect width="500" height="340" fill="url(#dots)"/>
      <rect x="18" y="18" width="464" height="111" rx="10" fill="white" stroke="#aabbe1"/>
      <text x="37" y="50">{t("Agent host", "Agent 宿主")}</text>
      <text x="462" y="50" text-anchor="end" class="label">{t("Native adapter", "原生适配器")}</text>
      <rect x="37" y="67" width="293" height="44" rx="6" fill="#1849df"/>
      <text x="52" y="95" fill="white">E1 · {t("Observed execution", "正在观察的执行")}</text>
      <path d="M330 89h34m-6-6 6 6-6 6" fill="none" stroke="#7785a6" stroke-width="1.8"/>
      <rect x="371" y="67" width="91" height="44" rx="6" fill="#f3f6ff" stroke="#a2b5dd" stroke-dasharray="4 3"/>
      <text x="416" y="95" text-anchor="middle" fill="#4b5c80">E2</text>
      <g fill="#1849df">
        <path d="M61 111v144" stroke="#1849df" stroke-width="2.5"/>
        <path d="M54 248h14l-7 12z"/>
        <text x="79" y="187">{t("Observe", "观察")}</text>
      </g>
      <text x="79" y="210" class="label">{t("Read events", "读取事件")}</text>
      <g fill="#027359">
        <path d="M277 117v143" stroke="#027359" stroke-width="2.5" stroke-dasharray="6 4"/>
        <path d="M270 123h14l-7-12z"/>
        <text x="295" y="187">{t("Intervene", "介入")}</text>
      </g>
      <text x="295" y="210" class="label">{t("Optional · E1 only", "按需发送 · 仅限 E1")}</text>
      <rect x="37" y="260" width="425" height="61" rx="9" fill="#111f40"/>
      <circle cx="62" cy="291" r="9" fill="none" stroke="#8aeacf" stroke-width="2"/>
      <circle cx="62" cy="291" r="3.5" fill="#8aeacf"/>
      <text x="85" y="297" fill="white">{t("Independent reviewer", "独立审阅者")}</text>
      <text x="443" y="297" fill="#cbd9ff" text-anchor="end" class="cmd">o2i review</text>
    </svg>"""


def page(repo, zh):
    def t(en, cn):
        return cn if zh else en

    root = "../" if zh else ""
    other = t("zh/index.html", "../index.html")
    archive = root + t("0.2/en/index.html", "0.2/index.html")
    release = f"{repo}/releases/tag/{SDK}"
    docs = f"{repo}/blob/{SDK}/docs"
    intro = t(
        "O2I lets a reviewer follow a running agent from a separate process. Steering requires its own permission and targets exactly one execution.",
        "从独立进程观察 Agent 的工作，自主决定何时介入。指导只对观察到的那次执行有效，不会误入下一轮。",
    )
    install = f"""git clone --depth 1 --branch {SDK} \\
  {repo}.git
cd o2i-protocol
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
o2i demo"""

    def option(group, value, title, checked=False):
        return f"""<label><input type="radio" name="{group}" value="{value}"{" checked" if checked else ""}>
          <span>{title}</span></label>"""

    def result(key, action, caption, title, evidence):
        return f"""<div data-result="{key}"{"" if key == "codex" else " hidden"}>
          <div><code>{action}</code><p>{caption}</p></div>
          <div><strong>{title}</strong><p>{evidence}</p></div>
        </div>"""

    def row(name, doc, unit, scope, version):
        return f"""<tr><th scope="row"><a href="{docs}/{doc}">{name} ↗</a></th>
          <td>{unit}</td><td>{scope}</td><td><small>{version}</small></td></tr>"""

    # Keep the markup and its bilingual strings together.
    # fmt: off
    quickstart = f"""
<section id="start"><div class="wrap start">
  <div>
    <div class="eyebrow">{t("01", "02")} / {t("Quickstart", "快速开始")}</div>
    <h2>{t('Run O2I locally.', '本地运行 O2I。')}</h2>
    <p>{t('Use Python 3.11+ on Linux or macOS. The demo runs two local processes. No model or API key required.', '需要 Linux 或 macOS 以及 Python 3.11+。两个本地进程直接通信，无需模型和 API 密钥。')}</p>
    <p>{t('Watch the writer switch to Celsius after a steer. A late interrupt reaches the host after E1 ends. The host reports <code>stale</code> and E2 keeps running.', '写作 Agent 按指导改用摄氏度。随后，发给 E1 的打断请求在 E2 开始后才到达。')}</p>
    <div class="links"><a href="{release}">{t('Release', '发行版')} {SDK} ↗</a><a href="{docs}/python.md">Python SDK ↗</a></div>
  </div>
  <div class="shell">
    <div><span>Shell · {SDK}</span>
      <button type="button" data-done="{t("Copied", "已复制")}" data-manual="{t("Select and copy", "请手动复制")}" aria-live="polite">{t("Copy", "复制")}</button>
    </div>
    <pre><code>{escape(install)}</code></pre>
    <samp>Late E1   stale · E2 still active</samp>
  </div>
</div></section>
"""
    return f"""<!doctype html>
<html lang="{t("en", "zh-CN")}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>O2I · {t("Observation-to-Intervention Protocol", "观察与介入协议")}</title>
<meta name="description" content="{escape(intro)}">
<link rel="icon" href="{root}mark.svg">
<link rel="stylesheet" href="{root}developers.css">
{t('<link rel="stylesheet" href="home.css">', '')}<script defer src="{root}developers.js"></script>
</head>
<body>
<header><div class="wrap bar">
  <a href="index.html" class="brand"><img alt="" src="{root}mark.svg" width="36" height="36">O2I{t(f"<small>{SDK}</small>", "")}</a>
  <nav>
    <a href="{t('#start', '#review')}">{t("Quickstart", "审阅演示")}</a>
    <a href="{t('#review', '#start')}">{t("Reviewer", "快速开始")}</a>
    <a href="#adapters">{t("Adapters", "适配器")}</a>
    <a href="{repo}/blob/{SDK}/spec/README.md">{t("Spec", "协议规范")} ↗</a>
  </nav>
  <a class="language" href="{other}" lang="{t('zh-CN','en')}">{t('中文','English')}</a>
  <a href="{repo}">GitHub ↗</a>
</div></header>
<main>
<section class="wrap hero">
  <div>
    <div class="eyebrow">Observation-to-Intervention Protocol</div>
    <h1>{t("Observe first.", "持续观察。")}<br><em>{t("Intervene precisely.", "按需介入。")}</em></h1>
    <p>{intro}</p>
    <div class="links">
      <a class="primary" href="#start">{t("Get started", "快速开始")} ↓</a>
      <a href="#review">{t("Try the reviewer", "体验独立审阅")} →</a>
    </div>
  </div>
  {diagram(t) if zh else (HERE / 'scope.html').read_text(encoding='utf-8').strip()}
</section>{quickstart if not zh else ""}

<section id="review"><div class="wrap">
  <div class="eyebrow">{t("02", "01")} / {t("Interactive example", "交互演示")}</div>
  <h2>{t("One reviewer, two harnesses.", "同一个审阅者，两种执行环境。")}</h2>
  <p>{t("A tool fails during execution E1. Switch the runtime or the review conditions to see what the reviewer can do.", "执行 E1 期间，一次工具调用失败了。切换运行环境或审阅条件，查看审阅者如何处理。")}</p>
  <div class="lab">
    <form>
      <fieldset><legend>{t("Runtime", "运行环境")}</legend>
        {option("runtime", "codex", "Codex", True)}
        {option("runtime", "claude", "Claude Code")}
      </fieldset>
      <fieldset><legend>{t("Review conditions", "审阅条件")}</legend>
        {option("mode", "act", t("Allow feedback", "允许反馈"), True)}
        {option("mode", "read", t("Read only", "只读"))}
        {option("mode", "stale", t("E1 ends during review", "审阅时 E1 结束"))}
      </fieldset>
    </form>
    <div class="trace" aria-live="polite" aria-atomic="true">
      <div class="labels">
        <span>01 · {t("Observation", "观察")}</span>
        <span>02 · {t("Reviewer decision", "审阅决策")}</span>
        <span>03 · {t("Evidence", "结果与证据")}</span>
      </div>
      <div class="input"><code>operation.ended</code>
        <p data-runtime="codex">{t('Codex reports a failed command.', 'Codex 报告命令执行失败。')}</p>
        <p data-runtime="claude" hidden>{t('The SDK tool returns an error flag.', 'SDK 工具返回错误标记。')}</p>
        <small>outcome = failed</small>
      </div>
      {result('codex', 'steer → E1',
        t('The adapter binds the correction to the original Codex turn.', '适配器将纠正建议绑定到原来的 Codex 回合。'),
        t('Input delivered', '指导已送达'),
        t('A matching echo confirms delivery. The next model request contains the correction once.', '回显确认送达。下一次模型请求中同一条建议只出现一次。'))}
      {result('claude', 'message → inbox',
        t('This stream cannot target a single response. The reviewer sends a note to the maintainer.', '该输入流无法限定只影响本次响应。审阅者给维护者留言。'),
        t('Inbox received the note', '收件箱收到留言'),
        t('The note stays out of both model requests. The recipient decides when to read it.', '两次模型请求都不含留言。收件人自行决定何时阅读。'))}
      {result('read', 'observe',
        t('The reviewer records the failure and stays silent.', '审阅者记录失败，不发送反馈。'),
        t('No input sent', '未发送输入'),
        t('Reading events requires its own grant. It gives no permission to change E1.', '读取事件需要独立授权。观察权限不包含修改 E1 的权限。'))}
      {result('stale', 'stale',
        t('The reviewer checks E1 again before sending. E1 has ended.', '发送前再次检查，发现 E1 已结束。'),
        t('E2 continues', 'E2 继续执行'),
        t('The reviewer drops the old decision. Acting on E2 requires a fresh observation.', '审阅者放弃过期决策。要介入 E2，必须重新观察。'))}
    </div>
    <div class="command">
      <code>o2i review "$AUTHORITY" "$EXECUTION"<span> --steer --notify "$AGENT" --context "$CONTEXT"</span></code>
      <a href="{docs}/reviewer.md#attach-a-separate-process">{t("Connect a reviewer", "连接审阅者")} ↗</a>
    </div>
    <noscript>{t("Enable JavaScript to switch examples.", "启用 JavaScript 以切换示例。")}</noscript>
  </div>
  <div class="caption"><p>{t("This example runs in your browser with scripted responses. No commands are sent.", "本地示意，依据真实 CLI 与预设模型响应的集成测试。发送反馈需单独授权。")}</p>
    <a href="{docs}/reviewer.md">{t("Reviewer guide", "复现实验")} ↗</a>
    <a href="{docs}/field-notes.md">{t("Field notes", "实测记录")} ↗</a></div>
</div></section>
{quickstart if zh else ""}
<section id="adapters"><div class="wrap">
  <div class="eyebrow">03 / {t("Adapter guides", "适配器指南")}</div>
  <h2>{t("What counts as one execution?", "一次执行的边界在哪里？")}</h2>
  <p>{t("Bind the smallest unit the host can reliably identify. Each new execution gets its own address.", "选择宿主能可靠识别的最小工作单元。每次执行拥有独立的地址。")}</p>
  <table>
    <thead><tr><th>{t('Adapter', '适配器')}</th><th>{t('One execution', '一次执行')}</th><th>{t('Available controls', '可选控制')}</th><th>{t('Adapter since', '适配器引入版本')}</th></tr></thead>
    <tbody>
      {row('Codex', 'adapters.md#codex', t('One turn', '一个回合'), t('Steer and interrupt via RPC', '通过 RPC 指导或打断'), "v0.1.0")}
      {row('Claude Code', 'adapters.md#claude-code', t('One response stream', '一次响应流'), t('Interrupt with an exclusive client', '独占客户端时可打断'), "v0.1.0")}
      {row('OpenAI Agents SDK', 'agents.md', t('One streamed run', '一次流式运行'), t('Queue input or request cancellation', '输入排队或请求取消'), "v0.3.1")}
      {row('LangGraph', 'langgraph.md', t('One graph invocation', '一次图运行'), t('Observe locally or interrupt an Agent Server run', '本地只读，Agent Server 可按运行 ID 打断'), "v0.3.1")}
    </tbody>
  </table>
  <div class="caption"><p><code>o2i check</code> · {t('Run the reference checks in an isolated fixture.', '在隔离的测试环境中运行参考实现自检。')}</p>
    <a href="{docs}/conformance.md">{t('Check your adapter', '验证适配器')} ↗</a></div>
  <div class="links">
    <a href="{docs}/adapter-guide.md">{t("Build an adapter", "编写适配器")} ↗</a>
    <a href="{docs}/architecture.md">{t("Architecture", "架构说明")} ↗</a>
    <a href="{repo}/tree/main/src/o2i">{t("Source code", "源码")} ↗</a>
  </div>
</div></section>
</main>
<footer><div class="wrap bar">
  <span>O2I · MIT</span>
  <a href="{repo}/releases/tag/v0.3.0">v0.3.0 ↗</a>
  <a href="{archive}">{t("0.2 archive &amp; presentation", "0.2 历史版本与演示")} ↗</a>
</div></footer>
</body>
</html>
"""
    # fmt: on


def homepages(dist, site):
    for folder, zh in [(dist, False), (dist / "zh", True)]:
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "index.html").write_text(page(site["repo"], zh), encoding="utf-8")
    (dist / "mark.svg").write_text(site["logo"], encoding="utf-8")
    for name in ("developers.css", "developers.js", "home.css"):
        shutil.copyfile(HERE / name, dist / name)
