const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const path = require("node:path");
const { test } = require("node:test");
const { setTimeout: delay } = require("node:timers/promises");

const project = "demo-inbbi";
const functionsApi = `http://127.0.0.1:5001/${project}/us-central1/api`;
const tokenPath = "/api/v1/auth/firebase/token";
const profilePath = "/api/v1/firebase/profile";
const authEmulator = "http://127.0.0.1:9099/identitytoolkit.googleapis.com/v1";
const firestoreDocuments =
  `http://127.0.0.1:8081/v1/projects/${project}/databases/(default)/documents`;

function fixtureUrl() {
  const configured = process.env.INBBI_SESSION_API_URL;
  assert.ok(configured, "the local FastAPI fixture URL is required");
  const url = new URL(configured);
  assert.ok(
    url.protocol === "http:" && url.hostname === "127.0.0.1" && url.port &&
      url.pathname === "/api/v1/auth/me" && !url.search && !url.hash &&
      !url.username && !url.password,
    "the session API URL must point to the local fixture",
  );
  return url;
}

async function startFixture(t, sessionMe) {
  const fixture = spawn(process.env.INBBI_TEST_PYTHON || "python", [
    path.join(__dirname, "fixtures", "session_api.py"), sessionMe.port,
  ], { cwd: path.resolve(__dirname, "../.."), stdio: "ignore", windowsHide: true });
  let startFailure;
  fixture.on("error", (error) => {
    startFailure = error.code || "unknown";
  });
  const closed = new Promise((resolve) => fixture.once("close", resolve));
  t.after(async () => {
    if (fixture.exitCode === null && fixture.signalCode === null) {
      fixture.kill();
    }
    await closed;
  });

  const healthUrl = new URL("/healthz", sessionMe);
  const deadline = Date.now() + 15_000;
  while (Date.now() < deadline) {
    assert.ok(!startFailure, `could not start the FastAPI fixture (${startFailure})`);
    assert.equal(fixture.exitCode, null, "FastAPI fixture exited before becoming ready");
    try {
      const response = await fetch(healthUrl, { signal: AbortSignal.timeout(500) });
      if (response.ok && (await response.json()).status === "ok") {
        return;
      }
    } catch {
      // The fixture is still starting.
    }
    await delay(150);
  }
  assert.fail("the FastAPI fixture did not become ready within 15 seconds");
}

function bearer(token) {
  return { Authorization: `Bearer ${token}` };
}

async function request(url, { method = "GET", headers, body } = {}) {
  if (body !== undefined) {
    headers = { ...headers, "Content-Type": "application/json" };
  }
  return fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    redirect: "error",
    signal: AbortSignal.timeout(15_000),
  });
}

async function expectError(response, status, error) {
  assert.equal(response.status, status);
  const body = await response.json();
  assert.ok(body.error === error, `expected the ${error} error code`);
}

async function login(sessionMe, loginId) {
  const response = await request(new URL("login", sessionMe), {
    method: "POST",
    body: { loginId, password: "fixture-password" },
  });
  assert.equal(response.status, 200, "FastAPI fixture login");
  const { accessToken, refreshToken } = await response.json();
  assert.ok(
    typeof accessToken === "string" && accessToken.length > 0 &&
      typeof refreshToken === "string" && refreshToken.length > 0,
    "fixture login must issue both app tokens",
  );
  const me = await request(sessionMe, { headers: bearer(accessToken) });
  assert.equal(me.status, 200, "FastAPI session must be active");
  const { userId } = await me.json();
  assert.ok(/^[a-f0-9]{64}$/.test(userId), "FastAPI must return an opaque user ID");
  return { accessToken, refreshToken, userId };
}

async function issueFirebaseToken(accessToken, base = functionsApi, origin) {
  const headers = bearer(accessToken);
  if (origin) headers.Origin = origin;
  const response = await request(base + tokenPath, {
    method: "POST",
    headers,
  });
  assert.equal(response.status, 200, "the bridge must issue a custom token");
  assert.ok(response.headers.get("cache-control")?.includes("no-store"));
  if (origin) assert.equal(response.headers.get("access-control-allow-origin"), origin);
  const { customToken } = await response.json();
  assert.ok(typeof customToken === "string" && customToken.length > 0);
  const exchange = await request(`${authEmulator}/accounts:signInWithCustomToken?key=demo-key`, {
    method: "POST",
    body: { token: customToken, returnSecureToken: true },
  });
  assert.equal(exchange.status, 200, "the Auth emulator must exchange the custom token");
  const { idToken } = await exchange.json();
  assert.ok(typeof idToken === "string" && idToken.length > 0);
  return idToken;
}

function readProfile(accessToken, idToken) {
  const headers = accessToken ? bearer(accessToken) : {};
  if (idToken) {
    headers["X-Firebase-ID-Token"] = idToken;
  }
  return request(functionsApi + profilePath, { headers });
}

async function expectOwnProfile(session, idToken) {
  const response = await readProfile(session.accessToken, idToken);
  assert.equal(response.status, 200, "paired tokens must return the user's profile");
  const { uid, createdAt } = await response.json();
  assert.equal(uid, session.userId);
  assert.equal(typeof createdAt, "string");
  assert.ok(Number.isFinite(Date.parse(createdAt)) && createdAt.endsWith("Z"));
  return createdAt;
}

async function expectFirestoreDenied(uid, idToken) {
  const documentUrl = `${firestoreDocuments}/users/${uid}`;
  const headers = idToken ? bearer(idToken) : {};
  const read = await request(documentUrl, { headers });
  assert.equal(read.status, 403, "direct Firestore read must be denied");
  const write = await request(documentUrl, {
    method: "PATCH",
    headers,
    body: { fields: { uid: { stringValue: uid } } },
  });
  assert.equal(write.status, 403, "direct Firestore write must be denied");
}

async function verifyWebSession(sessionMe) {
  const origin = "http://127.0.0.1:8080";
  const webPost = (route, body, cookie) => request(new URL(route, sessionMe), {
    method: "POST",
    headers: cookie ? { Origin: origin, Cookie: cookie } : { Origin: origin },
    body,
  });
  function expectCredentialedCors(response) {
    assert.equal(response.headers.get("access-control-allow-origin"), origin);
    assert.equal(response.headers.get("access-control-allow-credentials"), "true");
  }
  const authCookiePath = /;\s*Path=\/api\/v1\/auth(?:;|$)/i;

  const preflight = await request(new URL("login", sessionMe), {
    method: "OPTIONS",
    headers: {
      Origin: origin,
      "Access-Control-Request-Method": "POST",
      "Access-Control-Request-Headers": "content-type",
    },
  });
  assert.equal(preflight.status, 200);
  expectCredentialedCors(preflight);

  const loginResponse = await webPost("login", {
    loginId: "fixture-student-a", password: "fixture-password",
  });
  assert.equal(loginResponse.status, 200);

  async function readWebSession(response) {
    expectCredentialedCors(response);
    const body = await response.json();
    assert.ok(typeof body.accessToken === "string" && body.accessToken.length > 0);
    assert.ok(Number.isInteger(body.expiresIn) && body.expiresIn > 0);
    assert.equal(Object.hasOwn(body, "refreshToken"), false);
    const cookie = response.headers.get("set-cookie");
    assert.ok(cookie?.startsWith("inbbi_refresh="), "refresh cookie must be present");
    assert.ok(authCookiePath.test(cookie), "refresh cookie must be scoped to the auth API");
    assert.ok(/;\s*HttpOnly(?:;|$)/i.test(cookie), "refresh cookie must be HttpOnly");
    assert.ok(/;\s*SameSite=lax(?:;|$)/i.test(cookie), "refresh cookie must use SameSite=Lax");
    assert.ok(!/;\s*Secure(?:;|$)/i.test(cookie), "local HTTP fixture must allow cookie updates");
    return { accessToken: body.accessToken, cookie: cookie.split(";")[0] };
  }

  const initial = await readWebSession(loginResponse);
  const refresh = await webPost("refresh", {}, initial.cookie);
  assert.equal(refresh.status, 200);
  const rotated = await readWebSession(refresh);
  assert.ok(rotated.cookie !== initial.cookie, "refresh must rotate the cookie");
  const idToken = await issueFirebaseToken(rotated.accessToken, sessionMe.origin, origin);
  const profile = await readProfile(rotated.accessToken, idToken);
  assert.equal(profile.status, 200);
  await profile.json();

  const logout = await webPost("logout", {}, rotated.cookie);
  assert.equal(logout.status, 204);
  expectCredentialedCors(logout);
  const clearedCookie = logout.headers.get("set-cookie") ?? "";
  assert.ok(authCookiePath.test(clearedCookie), "logout must clear the cookie at the auth path");
  assert.ok(/;\s*Max-Age=0(?:;|$)/i.test(clearedCookie),
    "logout must clear the refresh cookie");
  await expectError(await webPost("refresh", {}, rotated.cookie), 401, "invalid_credentials");
  await expectError(await readProfile(rotated.accessToken, idToken), 401, "invalid_credentials");
}

test("Firebase identity endpoints enforce the browser origin allowlist", async () => {
  const origin = "http://127.0.0.1:8080";
  for (const [route, method, requestedHeaders] of [
    [tokenPath, "POST", ["authorization", "content-type"]],
    [profilePath, "GET", ["authorization", "x-firebase-id-token"]],
  ]) {
    const response = await request(functionsApi + route, {
      method: "OPTIONS",
      headers: {
        Origin: origin,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": requestedHeaders.join(", "),
      },
    });
    assert.equal(response.status, 204);
    assert.equal(response.headers.get("access-control-allow-origin"), origin);
    assert.ok(response.headers.get("vary")?.toLowerCase().includes("origin"));
    const allowedMethods = response.headers.get("access-control-allow-methods")?.split(/,\s*/);
    const allowedHeaders = response.headers.get("access-control-allow-headers")?.toLowerCase().split(/,\s*/);
    assert.ok(allowedMethods?.includes(method));
    assert.ok(requestedHeaders.every((header) => allowedHeaders?.includes(header)));
    const denied = await request(functionsApi + route, {
      method,
      headers: { Origin: "http://127.0.0.1:8082" },
    });
    await expectError(denied, 403, "forbidden");
    assert.equal(denied.headers.get("access-control-allow-origin"), null);
  }
});

test("Firebase bridge preserves FastAPI identity and keeps Firestore server-only",
  { timeout: 120_000 }, async (t) => {
    const sessionMe = fixtureUrl();
    await startFixture(t, sessionMe);
    await expectError(await request(functionsApi + tokenPath, { method: "POST" }), 401, "invalid_credentials");

    const first = await login(sessionMe, "fixture-student-a");
    const second = await login(sessionMe, "fixture-student-b");
    assert.notEqual(first.userId, second.userId);
    const firstToken = await issueFirebaseToken(first.accessToken);
    const secondToken = await issueFirebaseToken(second.accessToken);
    const firstCreatedAt = await expectOwnProfile(first, firstToken);
    await expectOwnProfile(second, secondToken);
    const renewedToken = await issueFirebaseToken(first.accessToken);
    assert.equal(await expectOwnProfile(first, renewedToken), firstCreatedAt);

    await expectError(await readProfile(first.accessToken), 401, "invalid_credentials");
    await expectError(await readProfile(undefined, firstToken), 401, "invalid_credentials");
    await expectError(await readProfile(first.accessToken, secondToken), 403, "forbidden");
    await expectError(await readProfile(second.accessToken, firstToken), 403, "forbidden");
    await expectFirestoreDenied(first.userId);
    await expectFirestoreDenied(first.userId, firstToken);
    await expectFirestoreDenied(first.userId, secondToken);

    const logout = await request(new URL("logout", sessionMe), {
      method: "POST",
      body: { refreshToken: first.refreshToken },
    });
    assert.equal(logout.status, 204, "the fixture must revoke the app session");
    const lookup = await request(`${authEmulator}/accounts:lookup?key=demo-key`, {
      method: "POST",
      body: { idToken: firstToken },
    });
    assert.equal(lookup.status, 200, "the Firebase ID token remains valid after FastAPI logout");
    await expectError(await readProfile(first.accessToken, firstToken), 401, "invalid_credentials");
    await expectError(await request(functionsApi + tokenPath, {
      method: "POST",
      headers: bearer(first.accessToken),
    }), 401, "invalid_credentials");
    await expectOwnProfile(second, secondToken);
    await t.test("Flutter web cookie lifecycle works with Firebase", () => verifyWebSession(sessionMe));
  });
