"""Assemble the Chinese presentation and its reading material into one portable file."""

import argparse
import base64
import json
import re
from html import escape
from pathlib import Path

DIST = Path(__file__).resolve().parents[1] / "dist" / "0.2"


def package():
    def read(name):
        return (DIST / name).read_text(encoding="utf-8")

    html = read("index.html")
    meta = json.loads(read("version.json"))
    articles = []
    for slug in ["guide", *meta["articles"], "source"]:
        article = read(f"{slug}.html").split("<article", 1)[1].split("</article>", 1)[0]
        article = f'<article id="read-{slug}"' + article + "</article>"
        article = article.replace('id="part-', f'id="{slug}-part-').replace(
            'href="#part-', f'href="#{slug}-part-'
        )
        articles.append(article.replace("<h1>", '<h2 class="readtitle">').replace("</h1>", "</h2>"))
    body = (
        '<div class="supplements">'
        + "".join(articles)
        + f'<pre id="versions">{escape(read("version.json"))}</pre></div>'
    )
    html = html.replace("</main>", body + "</main>")
    html = html.replace('href="index.html"', 'href="#main"').replace(
        'href="journal.html"', 'href="#notes"'
    )
    html = re.sub(r'<a class="lang".*?</a>', "", html)
    html = re.sub(r'href="([a-z-]+)\.html"', r'href="#read-\1"', html)
    html = html.replace('href="version.json"', 'href="#versions"')
    icon = base64.b64encode((DIST / "mark.svg").read_bytes()).decode()
    html = html.replace('"mark.svg"', f'"data:image/svg+xml;base64,{icon}"')
    html = html.replace(
        '<link rel="stylesheet" href="paper.css">', "<style>" + read("paper.css") + "</style>"
    )
    html = html.replace('<script defer src="reader.js"></script>', "")
    script = read("reader.js")
    html = html.replace(
        "</body>",
        f"""<script>
    {script}
    if (!location.hash) document.querySelector("[data-start]").click();
    </script></body>""",
    )
    targets = re.findall(r'id="([^"]+)"', html)
    if len(set(targets)) != len(targets) or set(re.findall(r'href="#([^"]+)"', html)) - set(
        targets
    ):
        raise ValueError("Broken internal anchor in standalone presentation")
    if re.search(r'(?:href|src)="(?!#|https://|data:)', html):
        raise ValueError("Standalone presentation requires a local dependency")
    return html


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    destination = parser.parse_args().out
    destination.write_text(package(), encoding="utf-8")
