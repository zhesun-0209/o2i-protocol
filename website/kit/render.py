"""Static journal renderer. All pages work on disk and under a path prefix."""

import json
import re
import shutil
from html import escape
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIST = ROOT / "dist"


def link(href, label, cls=""):
    return f'<a class="{cls}" href="{escape(href)}">{label}</a>'


def codebox(match):
    lang, code = match.groups()
    return (
        f'<div class="snippet"><div><span>{lang}</span>'
        f'<button type="button" class="copy"></button></div><pre><code>{code}</code></pre></div>'
    )


def sequence(flow):
    left, right, caption, *events = flow
    steps = []
    for direction, message in events:
        steps.append(f'<li class="{direction}"><span>{escape(message)}</span></li>')
    return f"""<figure class="sequence">
        <div><strong>{left}</strong><strong>{right}</strong></div>
        <ol>{"".join(steps)}</ol><figcaption>{caption}</figcaption></figure>"""


def render(site, lang, root_lang):
    zh = lang == "zh"

    def tr(a, b):
        return a if zh else b

    here = DIST if lang == root_lang else DIST / lang
    here.mkdir(exist_ok=True, parents=True)
    assets = "" if here == DIST else "../"
    alternate = ("en/" if zh else "zh/") if here == DIST else "../"
    name, color = site["name"], site["color"]
    info = site["texts"][lang]
    notes = {}
    for slug in site["notes"] + ["guide", "source"]:
        raw = (ROOT / lang / (slug + ".md")).read_text(encoding="utf-8").strip()
        title, summary, doc = raw.split("\n\n", 2)
        assert title.startswith("# ") and "\n" not in summary
        notes[slug] = (title[2:], summary, doc)

    def list_notes(slugs):
        rows = []
        for slug in slugs:
            title, summary, _ = notes[slug]
            rows.append(f'''<a class="entry" href="{slug}.html">
              <span class="tag">{info["categories"][slug]}</span>
              <div><h3>{title}</h3><p>{summary}</p></div>
              <span class="mono">{site["dates"][slug]}</span></a>''')
        return '<div class="entries">' + "".join(rows) + "</div>"

    def document(page, title, summary, content):
        nav = {
            "index": tr("概览", "Overview"),
            "guide": tr("指南", "Guide"),
            "journal": tr("博客", "Journal"),
            "source": tr("版本与代码", "Source"),
        }
        current = page if page in nav else "journal"
        menu = "".join(
            f'<a href="{item}.html"'
            + (' aria-current="page"' if item == current else "")
            + f">{label}</a>"
            for item, label in nav.items()
        )
        brand = (
            f'<a class="brand" href="index.html"><img alt="" height="32" width="32" '
            f'src="{assets}mark.svg"><span>{name}</span></a>'
        )
        src_link = link(site["repo"], "GitHub", "git") if site.get("repo") else ""
        other = tr("English", "简体中文")
        out = f'''<!doctype html>
<html lang="{tr("zh-Hans", "en")}" style="--ink:{color}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · {name}</title><meta name="description" content="{escape(summary)}">
<meta name="theme-color" content="#ffffff"><link rel="icon" href="{assets}mark.svg">
<link rel="stylesheet" href="{assets}paper.css"><script defer src="{assets}reader.js"></script></head>
<body><a class="skip" href="#main">{tr("跳到正文", "Skip to content")}</a>
<header><div class="wrap bar">{brand}<nav aria-label="{tr("主导航", "Main")}">{menu}</nav>
<div class="tools">{src_link}<a class="lang" lang="{tr("en", "zh-Hans")}" href="{alternate}{page}.html">{other}</a></div>
</div></header>
<main id="main" class="wrap">{content}</main>
<footer><div class="wrap end">{brand}<span>{info["footer"]}</span>
{link("source.html", site["revision"], "footcode mono")}</div></footer></body></html>'''
        (here / (page + ".html")).write_text(out, encoding="utf-8")

    def lab():
        cases = info["cases"]
        buttons = "".join(
            f'<button type="button" aria-pressed="{str(i == 0).lower()}">{case[0]}</button>'
            for i, case in enumerate(cases)
        )
        panels = []
        for i, (_, term, result, description) in enumerate(cases):
            panels.append(f"""<section class="scene" {"" if i == 0 else "hidden"}>
              <div class="output"><div class="mono">{info["receipt"]}</div><pre>{escape(term)}</pre></div>
              <div class="reading"><h3>{result}</h3><p>{description}</p></div></section>""")
        return f'''<div class="lab"><div class="options" role="group" aria-label="{info["trace"]}">
        {buttons}</div><div aria-live="polite">{"".join(panels)}</div></div>'''

    def graphic():
        return f'''<figure class="plot"><canvas data-shape="{site["shape"]}" role="img"
        aria-label="{info["alt"]}"></canvas><figcaption class="mono"><span>{info["plot"][0]}</span>
        <span>{info["plot"][1]}</span></figcaption></figure>'''

    content = f"""<section class="cover">
    <div class="lede"><div class="eyebrow mono">{info["label"]}</div>
    <h1>{name}</h1><h2>{info["headline"]}</h2><p>{info["subhead"]}</p>
    <div class="actions">{link("guide.html", info["cta"], "action")}{link("#explore", info["second"], "secondary")}</div>
    </div>{graphic()}</section>
    <section class="block" id="explore">
    <div class="eyebrow mono">{info["trace"]}</div><h2>{info["labtitle"]}</h2>
    <p class="intro">{info["question"]}</p>{lab()}
    {link(site["notes"][0] + ".html", info["more"], "textlink")}</section>
    <section class="block">
    <div class="eyebrow mono">{info["type"]}</div><h2>{info["read"]}</h2>
    {list_notes(site["notes"])}</section>"""
    document("index", info["headline"], info["subhead"], content)
    document(
        "journal",
        tr("博客", "Journal"),
        info["journal"],
        f"""<section class="heading"><div class="eyebrow mono">{info["type"]}</div>
        <h1>{info["read"]}</h1><p>{info["journal"]}</p></section>
        {list_notes(site["notes"])}""",
    )
    for slug, (title, summary, doc) in notes.items():
        meta = info["categories"].get(slug) or tr("技术文档", "Documentation")
        date = site["dates"].get(slug) or site["revision"]
        anchors = []

        def anchor(match, anchors=anchors):
            key = f"part-{len(anchors) + 1}"
            anchors.append(link("#" + key, match.group(1)))
            return f'<h2 id="{key}">{match.group(1)}</h2>'

        if slug == "source" and site["sha"] not in doc:
            raise ValueError("Source notes and site revision disagree")
        doc = re.sub(r"\]\(([a-z-]+)\.md\)", r"](\1.html)", doc)
        if "repo" in site:
            doc = doc.replace("](../../", f"]({site['repo']}/blob/{site['sha']}/")
        if slug == "source":
            doc += (
                "\n\n["
                + tr("机器可读版本", "Machine-readable version")
                + f"]({assets}version.json)"
            )
        body = markdown.markdown(doc, extensions=["tables", "fenced_code", "sane_lists"])
        body = re.sub(r"<h2>(.*?)</h2>", anchor, body)
        body = re.sub(
            r'<pre><code class="language-([\w-]+)">(.*?)</code></pre>', codebox, body, flags=re.S
        )
        body = body.replace("<table>", '<div class="scroll"><table>').replace(
            "</table>", "</table></div>"
        )
        if "<!-- LAB -->" in body:
            body = body.replace("<!-- LAB -->", lab())
        if "<!-- FLOW -->" in body:
            body = body.replace("<!-- FLOW -->", sequence(info["flow"]))
        if "chart" in site and "<!-- CHART -->" in body:
            body = body.replace("<!-- CHART -->", site["chart"](zh))
        if "{{" in body:
            raise ValueError(f"Unresolved content in {slug}")
        order = site["notes"] + ["guide"]
        next_slug = order[order.index(slug) + 1] if slug in site["notes"] else site["notes"][0]
        back = (
            link("journal.html", tr("博客", "Journal"))
            if slug in site["notes"]
            else link("index.html", name)
        )
        document(
            slug,
            title,
            summary,
            f"""<article class="article"><aside><div>{back}<span class="mono">{tr("页内目录", "Contents")}</span>
          {"".join(anchors)}</div></aside>
          <div class="copyarea"><div class="eyebrow mono">{meta} &nbsp; / &nbsp; {date}</div>
          <h1>{title}</h1><p class="summary">{summary}</p>
          <div class="prose">{body}</div>
          <div class="next"><span class="mono">{tr("继续阅读", "Read next")}</span>
          {link(next_slug + ".html", notes[next_slug][0])}</div></div></article>""",
        )


def publish(site):
    DIST.mkdir(exist_ok=True)
    for name in ("paper.css", "reader.js"):
        shutil.copyfile(HERE / name, DIST / name)
    (DIST / "mark.svg").write_text(site["logo"], encoding="utf-8")
    for lang in ("zh", "en"):
        render(site, lang, site.get("root", "zh"))
    (DIST / "version.json").write_text(
        json.dumps(
            {
                "project": site["name"],
                "revision": site["revision"],
                "source": site["sha"],
                "protocol": "0.2",
                "articles": site["notes"],
                "references": site["references"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
