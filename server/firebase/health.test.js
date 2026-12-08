const assert = require("node:assert/strict");
const { test } = require("node:test");
const { serveApi } = require("./api");

function send(method, path) {
  const headers = {};
  return serveApi({ method, path }, {
    set(name, value) {
      headers[name] = value;
    },
    status(code) {
      return { json: (body) => ({ code, body, headers }) };
    },
  });
}

test("GET /healthz returns the existing status contract", () => {
  assert.deepEqual(send("GET", "/healthz"), {
    code: 200,
    body: { status: "ok" },
    headers: {},
  });
});

test("POST /healthz allows only GET", () => {
  assert.deepEqual(send("POST", "/healthz"), {
    code: 405,
    body: { detail: "Method Not Allowed" },
    headers: { Allow: "GET" },
  });
});

test("a different path returns 404", () => {
  assert.deepEqual(send("GET", "/healthz/more"), {
    code: 404,
    body: { detail: "Not Found" },
    headers: {},
  });
});
