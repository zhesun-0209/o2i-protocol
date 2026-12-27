# Specification and source

The wire format is O2I 0.2. Release users and readers reproducing the engineering notes can select the exact source revision they need.

## Choose a revision

- The [v0.2.0 release](https://github.com/zhesun-0209/o2i-protocol/releases/tag/v0.2.0) points to `df71082`. The [quickstart](guide.md) uses this tag.
- The [journal snapshot](https://github.com/zhesun-0209/o2i-protocol/tree/2bb2758849313a2ac47aed4ac0b03fe8147683da) points to `2bb2758`. It adds event structure checks, the Node invitation example and native boundary tests. Its package metadata still reads 0.2.0.

```sh
git clone https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
git switch --detach 2bb2758849313a2ac47aed4ac0b03fe8147683da
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
o2i demo
```

The default suite needs OpenSSL. Node.js 22 or later enables the independent peer. Follow the [adapter guide](../../docs/adapters.md) to opt into the two real CLI suites. Local fixture responses exercise the integration boundary.

## Find the implementation

| Question | Pinned source |
| --- | --- |
| Identity, lifecycle, actions and errors | [Specification](../../spec/README.md) |
| Frame shape and examples | [JSON Schema](../../spec/schema.json) · [Test vectors](../../spec/vectors.json) |
| Authorization and references | [model.py](../../src/o2i/model.py) |
| Queues, invitations and receipt closure | [runtime.py](../../src/o2i/runtime.py) |
| Method dispatch and access checks | [protocol.py](../../src/o2i/protocol.py) |
| Client calls and cursors | [client.py](../../src/o2i/client.py) |
| Transport | [Duplex binding](../../docs/transport.md) · [wire.py](../../src/o2i/wire.py) |

## Before integrating

Discovery returns a candidate address. Verify the expected authority, provision credentials over a trusted channel and grant each direction independently. The reference implementation holds state in memory. A replacement process cannot assume earlier resource IDs or retry history are still valid.

[Deployment boundaries](../../SECURITY.md) · [Contributing](../../CONTRIBUTING.md)
