const assert = require("node:assert/strict");
const { test } = require("node:test");
const { createApi } = require("./api");
const { createIdentityBridge } = require("./identity");

const PATH = "/api/v1/course-deadlines";
const ORIGIN = "https://app.example";
const ENV = {
  INBBI_SESSION_API_URL: "https://backend.example/api/v1/auth/me",
  INBBI_FIREBASE_ALLOWED_ORIGINS: ORIGIN,
};
const BEARER = "Bearer synthetic_session";
const PAYLOAD = {
  status: "ready",
  collectedAt: "2026-12-09T00:00:00Z",
  items: [{
    id: "assignment:4:7", courseId: "4", sourceId: "7", kind: "assignment",
    title: "Sample assignment",
    url: "https://learn.inha.ac.kr/mod/assign/view.php?id=7",
    dueAt: "2026-12-10T01:00:00Z",
  }],
};

function send(api, method, { authorization = BEARER, origin = ORIGIN } = {}) {
  const summary = { headers: {} };
  const requestHeaders = { Authorization: authorization, Origin: origin };
  const request = { method, path: PATH, get: (name) => requestHeaders[name] };
  const response = {
    set(name, value) {
      summary.headers[name] = value;
      return this;
    },
    vary(value) {
      return this.set("Vary", value);
    },
    status(code) {
      summary.code = code;
      return this;
    },
    json(body) {
      summary.body = body;
      return summary;
    },
    end() {
      return summary;
    },
  };
  return api(request, response);
}

test("deadline reads forward only the app credential to the configured session origin", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(String(url), `https://backend.example${PATH}`);
    assert.equal(options.method, "GET");
    assert.equal(options.redirect, "manual");
    assert.equal(new Headers(options.headers).get("authorization"), BEARER);
    return Response.json(PAYLOAD);
  });
  const identity = createIdentityBridge({ env: ENV });
  const response = await send(createApi(identity, ENV), "GET");
  assert.equal(response.code, 200);
  assert.deepEqual(response.body, PAYLOAD);
  assert.equal(response.headers["Cache-Control"], "no-store");
  assert.equal(response.headers["Access-Control-Allow-Origin"], ORIGIN);
  assert.equal(fetch.mock.callCount(), 1);
});

test("deadline route rejects missing and expired sessions and does not follow redirects", async (t) => {
  let upstream = new Response(null, { status: 401 });
  const fetch = t.mock.method(globalThis, "fetch", async () => upstream);
  const api = createApi(createIdentityBridge({ env: ENV }), ENV);

  const missing = await send(api, "GET", { authorization: null });
  assert.equal(missing.code, 401);
  assert.equal(fetch.mock.callCount(), 0);
  const expired = await send(api, "GET");
  assert.equal(expired.code, 401);
  assert.equal(expired.body.error, "invalid_credentials");

  upstream = new Response(null, {
    status: 302, headers: { Location: "https://other.example/deadlines" },
  });
  assert.equal((await send(api, "GET")).code, 502);
  assert.equal(fetch.mock.callCount(), 2);
});

test("deadline route rejects malformed responses and preserves method and Origin rules", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () =>
    Response.json({ status: "unexpected", items: "not an array" }));
  const api = createApi(createIdentityBridge({ env: ENV }), ENV);
  const forbidden = await send(api, "GET", { origin: "https://other.example" });
  assert.equal(forbidden.code, 403);
  assert.equal((await send(api, "POST")).code, 405);
  const preflight = await send(api, "OPTIONS");
  assert.equal(preflight.code, 204);
  assert.equal(preflight.headers["Access-Control-Allow-Methods"], "GET, OPTIONS");
  assert.equal(fetch.mock.callCount(), 0);

  assert.equal((await send(api, "GET")).code, 502);
  assert.equal(fetch.mock.callCount(), 1);
});
