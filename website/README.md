# O2I developer site

The English and Chinese pages introduce the [protocol](../spec/README.md), show how a [reviewer](../docs/reviewer.md) can respond to the same operation failure on two different runtimes, and point to the [adapter guide](../docs/adapter-guide.md) and [checker](../docs/conformance.md). On the English home page, try **Observe**, **Message**, **Steer** and **Late steer** on the same diagram. The last choice shows why guidance for a closed execution leaves its successor untouched. The reviewer example lets you vary the runtime and review conditions. Both demonstrations run locally without connecting to an agent.

| Built page | English | 中文 |
| --- | --- | --- |
| Developer guide | `dist/index.html` | `dist/zh/index.html` |
| 0.2 journal and presentation | `dist/0.2/en/index.html` | `dist/0.2/index.html` |

## Rebuild the static site

Run from this directory inside the project checkout. Python 3.11 or newer is required. Markdown is a documentation-only dependency.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install Markdown==3.9
python -B build.py
python -m http.server --bind 127.0.0.1 --directory dist 8000
```

Open [the local preview](http://127.0.0.1:8000/) or open `dist/index.html` directly. The generated pages use relative paths and have no external runtime dependencies. Publish only the contents of `dist/` from a clean build. The builder leaves existing files in place. Start in a fresh checkout if upgrading from an older site layout.

The SDK tag in `kit/developers.py` pins the install command, specification and guide links. Before publishing, verify that the tag, GitHub release and linked documents are available. Test both languages, the copy button, both harnesses and all three review conditions at narrow and wide screen sizes. The local demo and reviewer examples exercise different paths.

## Historical 0.2 edition

| 中文 | English |
| --- | --- |
| [入门指南](zh/guide.md) | [Guide](en/guide.md) |
| [当打断晚到一轮](zh/late-interrupt.md) | [A late interrupt](en/late-interrupt.md) |
| [一条指导，四种证据](zh/receipts.md) | [Receipt evidence](en/receipts.md) |
| [只允许回答这一次](zh/one-reply.md) | [A single reply](en/one-reply.md) |
| [停止操作的边界](zh/boundaries.md) | [Protocol comparison](en/boundaries.md) |
| [复现版本](zh/source.md) | [Source index](en/source.md) |

Select **Present** on the archive home page or press P in a section. Use the left/right arrows or Page Up/Down to move, 1–5 on the case page to select an event, and Esc to return to reading. A direct example is `0.2/index.html#present-case`.

After building, `python kit/offline.py dist/meeting.html` creates an optional standalone Chinese presentation with its guide and articles embedded. Use a path outside `dist/` to keep the hosted tree unchanged. The portable file opens in presentation mode. External sources are optional references.

### Archive maintenance

- Edit the paired Markdown files under `zh/` and `en/`. Each begins with a title and one summary paragraph. Use relative links to sibling Markdown files. The renderer resolves them for the static site.
- `briefing.py` holds the bilingual overview and its cases. `build.py` provides the edition metadata and guide examples. The local `kit/` directory keeps the site independently buildable. Both guides use the same layout, language switcher, print styles and accessible buttons.
- A source revision identifies the code discussed in the articles. Keep it separate from the website commit. When changing the revision, verify the examples and update both source pages and `version.json` inputs. Never substitute the checkout tip for a historical experiment.
- Before release, open both editions, test the example choices and anchors, check narrow screens and verify source links. The cover is a schematic. A case explicitly labeled as a replay uses archived evidence.

The quickstart tracks tag `v0.2.0`. Engineering notes use `2bb2758`, which includes the additional Node invitation and native CLI checks. Run the [repository checks](../CONTRIBUTING.md) and compare the replay to `o2i demo` before updating it. Repository-relative references in article sources are pinned to that revision in the built site.
