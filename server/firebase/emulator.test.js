const assert = require("node:assert/strict");
const { test } = require("node:test");

const api = "http://127.0.0.1:5001/demo-inbbi/us-central1/api";

test("Firebase exposes the health endpoint and dispatches HTTP requests", async () => {
  const health = await fetch(`${api}/healthz`);
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: "ok" });

  const wrongMethod = await fetch(`${api}/healthz`, { method: "POST" });
  assert.equal(wrongMethod.status, 405);
  assert.equal(wrongMethod.headers.get("allow"), "GET");
  assert.deepEqual(await wrongMethod.json(), { detail: "Method Not Allowed" });

  const unknownPath = await fetch(`${api}/healthz/more`);
  assert.equal(unknownPath.status, 404);
  assert.deepEqual(await unknownPath.json(), { detail: "Not Found" });
});
