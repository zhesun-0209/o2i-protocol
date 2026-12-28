"""Shared components for the readable site and its offline presentation."""

from html import escape


def matrix(labels, rows, cls=""):
    head = "".join(f"<th scope='col'>{s}</th>" for s in labels)
    body = ""
    for row in rows:
        assert len(row) == len(labels)
        cols = "".join(
            f'<td data-field="{escape(label)}">{content}</td>'
            for label, content in zip(labels[1:], row[1:], strict=True)
        )
        body += f"<tr><th scope='row'>{row[0]}</th>{cols}</tr>"
    return f'<table class="gridtable {cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def layers(rows, hot=1):
    body = ""
    for index, (level, label, action, note) in enumerate(rows):
        body += f"""<div class="stratum{" hot" if index == hot else ""}">
        <small>{level}</small><strong>{label}</strong>
        <span>{action}</span><code>{note}</code></div>"""
    return f'<div class="layers">{body}</div>'


def points(rows):
    return (
        '<dl class="points">'
        + "".join(f"<div><dt>{name}</dt><dd>{desc}</dd></div>" for name, desc in rows)
        + "</dl>"
    )


def chart_pair(panel, side, cls=""):
    return f'<div class="columns {cls}"><div>{panel}</div><div>{side}</div></div>'


def flow(left, right, events, caption):
    rows = ""
    for direction, action, extra in events:
        rows += f"""<div class="message {direction}">
        <span>{action}</span><i aria-hidden="true"></i><code>{extra}</code></div>"""
    return f"""<figure class="exchange">
      <div class="roles"><strong>{left}</strong><strong>{right}</strong></div>
      <div class="lines">{rows}</div><figcaption>{caption}</figcaption></figure>"""


def replay(steps, label):
    switches = ""
    outcomes = ""
    for i, (action, detail, reply, title, explanation) in enumerate(steps):
        switches += f"""<button type="button" aria-pressed="{"true" if i == 0 else "false"}">
        <span>{i + 1:02}</span> {action}</button>"""
        outcomes += f"""<div class="outcome" {"" if i == 0 else "hidden"}>
        <div class="packet"><div>{detail}</div><pre>{escape(reply)}</pre></div>
        <div class="effect"><h3>{title}</h3><p>{explanation}</p></div></div>"""
    return f"""<div class="replay"><div class="choice" role="group" aria-label="{label}">{switches}</div>
      <div aria-live="polite">{outcomes}</div></div>"""


def chapter(key, item, title, lead, html, foot):
    return (
        key,
        item,
        f"""<h2>{title}</h2><p class="lead">{lead}</p>
        <div class="exhibit">{html}</div><div class="basis">{foot}</div>""",
    )


def brief(name, zh, eyebrow, headline, intro, art, chapters):
    def t(a, b):
        return a if zh else b

    start = t("开始演示", "Present")
    end = t("退出演示", "Exit")
    chapters = [
        (
            "start",
            t("开场", "Overview"),
            f"""<div class="opening">
        <div><div class="eyebrow mono">{eyebrow}</div><h1>{headline}</h1>
        <p>{intro}</p><div class="actions"><button class="action" type="button" data-start>{start}</button>
        <a class="secondary" href="#{chapters[0][0]}">{t("阅读全文", "Read the overview")}</a></div></div>
        {art}</div>""",
        ),
        *chapters,
    ]
    navigation = "".join(f'<a href="#{key}">{item}</a>' for key, item, _ in chapters[1:])
    header = f"""<div class="stagebar" hidden>
      <div><strong>{name}</strong><span class="stage-name"></span></div>
      <div><span class="shortcuts">{t("方向键翻页 · Esc 退出", "Arrow keys · Esc")}</span>
      <button type="button" data-exit>{end}</button></div></div>"""
    body = ""
    for i, (key, item, html) in enumerate(chapters):
        marker = f'<div class="topic"><span>{item}</span></div>' if i else ""
        body += f"""<section class="spread" id="{key}" aria-label="{item}">
          <div class="sheet">{marker}{html}</div></section>"""
        if i == 0:
            body += f'<nav class="rail" aria-label="{t("本页目录", "In this overview")}">{navigation}</nav>'
    return f"""<div class="brief">{header}{body}
        <div class="controlbar" hidden><div class="rail-progress"></div>
        <button type="button" data-back>{t("上一页", "Previous")}</button>
        <span role="status" aria-live="polite"></span>
        <button type="button" data-forward data-default="{t("下一页", "Next")}" data-restart="{t("回到开场", "Restart")}">{t("下一页", "Next")}</button>
        </div></div>"""
