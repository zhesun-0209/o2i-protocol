# Contributing

Before a protocol proposal, adapter upgrade or release, revisit the [architecture decisions and upstream comparisons](docs/architecture.md#test-the-boundary-before-expanding-the-protocol). Record which assumption changed and the smallest case that demonstrates it. Reuse the existing path when the behavior still holds.

Start with the smallest reproducible exchange. For a protocol change, describe which existing wire behavior is ambiguous, propose the new requirement, and include a positive and negative example. For an adapter, identify the native boundary that prevents a late intervention from reaching later work.

For a new harness or an upstream upgrade, include the [field mapping and compatibility checks](docs/compatibility.md#review-an-adapter-change) with the change. Report which runtime versions you exercised and which checks you skipped.

Run from a Python 3.11+ environment on Linux or macOS.

```sh
python -m pip install -e '.[test]'
ruff check
ruff format --check
python -m pytest -q
o2i demo
o2i check --adapter reference --json
python -m o2i check --adapter examples.check_codex:bind --json
```

The TLS tests use the OpenSSL CLI. The independent [JavaScript peer](examples/peer.mjs) uses Node.js 22+. The [native CLI tests](docs/adapters.md#reproduce-the-integration-checks) are opt-in and use local response fixtures. Do not commit transcripts, credentials, native agent configuration or session recordings.

For release checks, run the Conformance workflow manually to include pinned Codex and Claude CLI probes on Python 3.12. The weekly run also reports versions available upstream. Ordinary pushes and pull requests exercise both pinned Python SDKs and keep native CLIs optional. Run the same probes against candidate versions before updating pins. Record changes in target binding, evidence and operation outcomes in the [compatibility matrix](docs/compatibility.md#tested-runtimes). Include the [checker report](docs/conformance.md) and identify any unverified native effect.

Keep wire changes aligned across [the specification](spec/README.md), [schema](spec/schema.json), [vectors](spec/vectors.json) and tests. The Python implementation is one binding. Other implementations can use different internals.

Contributions are provided under the project's [MIT license](LICENSE).
