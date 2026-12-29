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
  if (reply.error) throw Object.assign(Error(method), { code: reply.error.code });
  return reply.result;
}

async function replyOnce(target) {
  const { items } = await call("requests.list", { target, wait_ms: 1000 });
  assert.equal(items.length, 1);
  const [{ id, kind, blocking, prompt }] = items;
  assert.equal(kind, "input");
  assert.equal(blocking, false);
  assert.equal(prompt, "Which bullet style?");
  const params = { target, id, answer: "Use dashes." };
  const { resolved, receipt } = await call("requests.respond", params);
  assert.equal(resolved, true);
  assert.equal(receipt.id, id);
  assert.equal(receipt.mode, "response");
  assert.deepEqual(receipt.execution, target);
  // The invitation is consumed. Query its receipt using the same target and ID.
  await assert.rejects(call("requests.respond", params), { code: -32002 });
  return receipt;
}

try {
  const hello = await call("hello", { version: "0.3", authority: randomUUID(), target: authority, token });
  assert.deepEqual(hello, { version: "0.3", authority });
  const { items: contexts } = await call("resources.list", { kind: "context" });
  const { items: [target] } = await call("context.follow", { target: contexts[0].ref });
  assert.equal(target.authority, authority);
  const before = await call("events.read", { target });
  const { agent, context, allowed, observations, progress, cursor } = await call("execution.get", { target });
  assert.ok(observations.includes("progress"));
  assert.equal(progress.text, "Checking the bullet style.");
  // Mail identifies an agent. Retry with the same ID, independently of the execution below.
  const note = { target: agent, context, id: randomUUID(), text: "Review in progress." };
  const accepted = await call("messages.send", note);
  assert.deepEqual(accepted, { target: agent, id: note.id, accepted: true });
  assert.deepEqual(await call("messages.send", note), accepted);
  assert.equal((await call("execution.get", { target })).cursor, cursor);
  console.log("Inbox accepted one note without changing the execution");
  const steer = allowed.includes("steer");
  let receipt = steer
    ? await call("intervention.submit", { target, id: randomUUID(), mode: "steer", text: "Use dashes." })
    : await replyOnce(target);
  assert.equal(receipt.evidence[0].stage, "accepted");
  const { id } = receipt;
  const method = steer ? "intervention.get" : "requests.receipt";
  do {
    receipt = await call(method, { target, id, after: receipt.evidence.length, wait_ms: 1000 });
    assert.equal(receipt.id, id);
    assert.deepEqual(receipt.execution, target);
    assert.equal(receipt.mode, steer ? "steer" : "response");
  } while (!receipt.closed);
  assert.equal(receipt.evidence.at(-1).stage, "delivered");
  const after = await call("events.read", { target, after: before.cursor });
  assert.equal(before.items.at(-1).data.bullet, "*");
  assert.equal(after.items[0].data.bullet, "-");
  assert.equal(after.closed, true);
  console.log(`Node.js → Python: * → - (${receipt.mode} delivered)`);
} finally {
  socket.end();
}
