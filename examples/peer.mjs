// A minimal single-flight client for the accompanying Unix socket example.
// No SDK. This host makes no reverse calls. General peers must handle both directions.
import { createConnection } from "node:net";
import { randomUUID } from "node:crypto";
import { createInterface } from "node:readline";
import { once } from "node:events";
import assert from "node:assert/strict";

const [authority, path] = process.argv.slice(2);
const token = process.env.O2I_TOKEN;
if (!authority || !path || !token) throw Error("Pass the authority, socket path and O2I_TOKEN");
const socket = createConnection(path);
await once(socket, "connect");
const frames = createInterface({ input: socket })[Symbol.asyncIterator]();

async function call(method, params) {
  const id = randomUUID();
  socket.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
  const reply = JSON.parse((await frames.next()).value);
  assert.equal(reply.jsonrpc, "2.0");
  assert.equal(reply.id, id);
  if (reply.error) throw Error(String(reply.error.code));
  return reply.result;
}

try {
  const hello = await call("hello", { version: "0.2", authority: randomUUID(), target: authority, token });
  assert.deepEqual(hello, { version: "0.2", authority });
  const { items: contexts } = await call("resources.list", { kind: "context" });
  const { items: [target] } = await call("context.follow", { target: contexts[0].ref });
  assert.equal(target.authority, authority);
  const before = await call("events.read", { target });
  const id = randomUUID();
  const edit = await call("intervention.submit", { target, id, mode: "steer", text: "Use dashes." });
  assert.equal(edit.evidence[0].stage, "accepted");
  let receipt = edit;
  while (!receipt.closed) {
    receipt = await call("intervention.get", { target, id, after: receipt.evidence.length, wait_ms: 1000 });
  }
  assert.equal(receipt.evidence.at(-1).stage, "delivered");
  const after = await call("events.read", { target, after: before.cursor });
  assert.equal(before.items.at(-1).data.bullet, "*");
  assert.equal(after.items[0].data.bullet, "-");
  assert.equal(after.closed, true);
  console.log("Node.js → Python: * → - (delivered)");
} finally {
  socket.end();
}
