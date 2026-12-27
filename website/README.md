# O2I guide and engineering journal

The local reader includes an interactive replay of the deterministic demo, a sequence diagram, copyable examples and a pinned source map.

| 中文 | English |
| --- | --- |
| [入门指南](zh/guide.md) | [Guide](en/guide.md) |
| [当打断晚到一轮](zh/late-interrupt.md) | [A late interrupt](en/late-interrupt.md) |
| [一条指导，四种证据](zh/receipts.md) | [Receipt evidence](en/receipts.md) |
| [只允许回答这一次](zh/one-reply.md) | [A single reply](en/one-reply.md) |
| [停止操作的边界](zh/boundaries.md) | [Protocol comparison](en/boundaries.md) |
| [复现版本](zh/source.md) | [Source index](en/source.md) |

## Rebuild the static site

Run from this directory inside the project checkout. Python 3.11 or newer is required. Markdown is a documentation-only dependency.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install Markdown==3.9
python -B build.py
python -m http.server --bind 127.0.0.1 --directory dist 8000
```

Open [the local preview](http://127.0.0.1:8000/) or open `dist/index.html` directly. The English edition is at `dist/en/index.html`. The generated pages have no external runtime dependencies. Publish only the contents of `dist/` from a clean build. Keep deployment state and generated files out of the source checkout.

## Maintenance

- Edit the paired Markdown files under `zh/` and `en/`. Each begins with a title and one summary paragraph. Use relative links to sibling Markdown files. The renderer resolves them for the static site.
- `build.py` contains the edition metadata, home copy, diagrams and scenarios. The local `kit/` directory keeps the site independently buildable. Both guides use the same layout, language switcher, print styles and accessible buttons.
- A source revision identifies the code discussed in the articles. Keep it separate from the website commit. When changing the revision, verify the examples and update both source pages and `version.json` inputs. Never substitute the checkout tip for a historical experiment.
- Before release, open both editions, test the example choices and anchors, check narrow screens and verify source links. The cover is an illustrative mathematical drawing. Only the methods and article data describe measurements.

The quickstart tracks tag `v0.2.0`. Engineering notes use `2bb2758`, which includes the additional Node invitation and native CLI checks. Run the [repository checks](../CONTRIBUTING.md) and compare the replay to `o2i demo` before updating it. Repository-relative references in article sources are pinned to that revision in the built site.
