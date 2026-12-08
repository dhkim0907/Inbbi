const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { createHash } = require("node:crypto");
const path = require("node:path");
const { test } = require("node:test");
const { setTimeout: delay } = require("node:timers/promises");
const { deleteApp, initializeApp } = require("firebase-admin/app");
const { getFirestore } = require("firebase-admin/firestore");
const { createNotifications } = require("./notifications");

const project = "demo-inbbi";
const api = `http://127.0.0.1:5001/${project}/us-central1/api/api/v1`;
const calendar = `${api}/calendar/app-events`;
const notifications = `${api}/notifications`;
const preferences = `${api}/notification-preferences`;
const january = `${api}/calendar/events?${new URLSearchParams({
  timeMin: "2026-12-31T15:00:00Z",
  timeMax: "2027-01-31T15:00:00Z",
})}`;

async function request(url, { method = "GET", token, body, headers = {} } = {}) {
  const requestHeaders = { ...headers };
  if (token) {
    requestHeaders.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) {
    requestHeaders["Content-Type"] = "application/json";
  }
  return fetch(url, {
    method,
    headers: requestHeaders,
    body: body === undefined ? undefined : JSON.stringify(body),
    redirect: "error",
    signal: AbortSignal.timeout(15_000),
  });
}

async function startSessionFixture(t) {
  assert.ok(process.env.INBBI_SESSION_API_URL, "the local session API URL is required");
  const sessionUrl = new URL(process.env.INBBI_SESSION_API_URL);
  assert.ok(
    sessionUrl.protocol === "http:" && sessionUrl.hostname === "127.0.0.1" &&
      sessionUrl.port && sessionUrl.pathname === "/api/v1/auth/me" &&
      !sessionUrl.username && !sessionUrl.password && !sessionUrl.search && !sessionUrl.hash,
    "the session API URL must point to the loopback fixture",
  );
  const fixture = spawn(process.env.INBBI_TEST_PYTHON || "python", [
    path.join(__dirname, "fixtures", "session_api.py"), sessionUrl.port,
  ], { cwd: path.resolve(__dirname, "../.."), stdio: "ignore", windowsHide: true });
  let startError;
  fixture.on("error", (error) => {
    startError = error.code || "unknown";
  });
  const closed = new Promise((resolve) => fixture.once("close", resolve));
  t.after(async () => {
    if (fixture.exitCode === null && fixture.signalCode === null) {
      fixture.kill();
    }
    await closed;
  });

  const health = new URL("/healthz", sessionUrl);
  const deadline = Date.now() + 15_000;
  while (Date.now() < deadline) {
    assert.ok(!startError, `could not start the session fixture (${startError})`);
    assert.equal(fixture.exitCode, null, "the session fixture exited before becoming ready");
    try {
      const response = await fetch(health, {
        redirect: "error", signal: AbortSignal.timeout(500),
      });
      if (response.ok && (await response.json()).status === "ok") {
        return sessionUrl;
      }
    } catch {
      // The fixture is still starting.
    }
    await delay(150);
  }
  assert.fail("the session fixture did not become ready within 15 seconds");
}

async function login(sessionUrl, loginId) {
  const response = await request(new URL("login", sessionUrl), {
    method: "POST", body: { loginId, password: "fixture-password" },
  });
  assert.equal(response.status, 200, "log in to the test I-Class session");
  const { accessToken, refreshToken } = await response.json();
  assert.ok(typeof accessToken === "string" && accessToken.length > 0);
  assert.ok(typeof refreshToken === "string" && refreshToken.length > 0);
  const me = await request(sessionUrl, { token: accessToken });
  assert.equal(me.status, 200, "load the app session user ID");
  const { userId } = await me.json();
  assert.match(userId, /^[a-f0-9]{64}$/);
  return { token: accessToken, refreshToken, userId };
}

async function expectJson(url, options, status) {
  const response = await request(url, options);
  assert.equal(response.status, status, `${options.method || "GET"} ${new URL(url).pathname}`);
  return response.json();
}

async function expectStatus(url, options, status) {
  const response = await request(url, options);
  assert.equal(response.status, status, `${options.method || "GET"} ${new URL(url).pathname}`);
  await response.body?.cancel();
}

function timed(title, start, end) {
  return { title, category: "일정", allDay: false, start, end };
}

async function verifyCalendar(first, second) {
  async function create(user, draft) {
    const event = await expectJson(calendar, { method: "POST", token: user.token, body: draft }, 201);
    assert.ok(typeof event.id === "string" && event.id.length > 0 && !event.id.startsWith("server:"));
    return event;
  }

  await expectStatus(january, {}, 401);
  await expectStatus(calendar, {
    method: "POST", token: first.token,
    body: timed("Invalid range", "2027-01-01T01:00:00Z", "2027-01-01T01:00:00Z"),
  }, 400);

  const overlapping = await create(first, {
    ...timed("Spans the month start", "2026-12-31T23:30:00+09:00", "2027-01-01T00:30:00+09:00"),
    location: "Room A", description: "Original memo",
  });
  assert.equal(overlapping.start, "2026-12-31T14:30:00.000Z");
  assert.equal(overlapping.end, "2026-12-31T15:30:00.000Z");
  const allDay = await create(first, {
    title: "New Year", category: "일정", allDay: true, start: "2027-01-01", end: "2027-01-02",
  });
  assert.equal(allDay.allDay, true);
  assert.equal(allDay.start, "2027-01-01");
  assert.equal(allDay.end, "2027-01-02");
  await create(first, timed("Ends at the month start", "2026-12-31T14:00:00Z", "2026-12-31T15:00:00Z"));
  await create(first, {
    title: "Prior all-day event", category: "일정", allDay: true,
    start: "2026-12-31", end: "2027-01-01",
  });
  await create(first, timed("Starts at next month", "2027-01-31T15:00:00Z", "2027-01-31T16:00:00Z"));
  const other = await create(second, timed("Other student", "2027-01-01T01:00:00Z", "2027-01-01T02:00:00Z"));

  async function checkIds(user, expected) {
    const page = await expectJson(january, { token: user.token }, 200);
    assert.deepEqual(page.items.map((event) => event.id), expected);
    assert.equal(page.nextCursor, null);
  }
  await checkIds(first, [overlapping.id, allDay.id]);
  await checkIds(second, [other.id]);

  const ownEvent = `${calendar}/${encodeURIComponent(overlapping.id)}`;
  await expectStatus(ownEvent, {
    method: "PATCH", token: second.token, body: { title: "Unauthorized update" },
  }, 404);
  await expectStatus(ownEvent, { method: "DELETE", token: second.token }, 404);
  const changed = await expectJson(ownEvent, {
    method: "PATCH", token: first.token,
    body: { title: "Updated", description: "", isCompleted: true },
  }, 200);
  assert.equal(changed.id, overlapping.id);
  assert.equal(changed.title, "Updated");
  assert.equal(changed.description, "");
  assert.equal(changed.location, "Room A");
  assert.equal(changed.isCompleted, true);
  assert.equal(changed.start, overlapping.start);
  await expectStatus(ownEvent, { method: "DELETE", token: first.token }, 204);
  await checkIds(first, [allDay.id]);
  await checkIds(second, [other.id]);
}

async function verifyCalendarProxy(sessionUrl, user) {
  const origin = "http://127.0.0.1:8080";
  const proxyCalendar = new URL("/api/v1/calendar/app-events", sessionUrl);
  const preflight = await request(proxyCalendar, {
    method: "OPTIONS",
    headers: {
      Origin: origin,
      "Access-Control-Request-Method": "POST",
      "Access-Control-Request-Headers": "authorization, content-type",
    },
  });
  assert.equal(preflight.status, 200);
  assert.equal(preflight.headers.get("access-control-allow-origin"), origin);
  assert.match(preflight.headers.get("access-control-allow-methods"), /\bPOST\b/);
  assert.match(preflight.headers.get("access-control-allow-headers"), /\bAuthorization\b/i);

  const response = await request(proxyCalendar, {
    method: "POST", token: user.token, headers: { Origin: origin },
    body: timed("Via Flutter's base URL", "2027-01-04T00:00:00Z", "2027-01-04T01:00:00Z"),
  });
  assert.equal(response.status, 201);
  assert.equal(response.headers.get("access-control-allow-origin"), origin);
  const item = await response.json();
  const direct = await expectJson(january, { token: user.token }, 200);
  assert.ok(direct.items.some((event) => event.id === item.id), "the proxied event persists in Firebase");

  const directUrl = new URL(january);
  const proxyList = new URL(`/api/v1/calendar/events${directUrl.search}`, sessionUrl);
  const listing = await request(proxyList, { token: user.token, headers: { Origin: origin } });
  assert.equal(listing.status, 200);
  assert.equal(listing.headers.get("access-control-allow-origin"), origin);
  assert.deepEqual(await listing.json(), direct);
}

function fixtureNotification(eventId, version, occurredAt) {
  return {
    type: "notification", eventId, version, eventType: "notice.created",
    title: "Example notice", body: "Fixture content",
    target: { type: "notice", id: "fixture-notice" }, deepLink: "", occurredAt,
  };
}

function notificationState(db, user, collection, id) {
  return db.collection("users").doc(user.userId).collection(collection).doc(id);
}

function keyFor(value) {
  return createHash("sha256").update(value).digest("hex");
}

async function verifyNotifications(db, first, second) {
  const service = createNotifications(() => db);
  const eventId = "unit/default 알림";
  const initial = fixtureNotification(eventId, 1, "2027-01-02T00:00:00.000Z");
  assert.equal(await service.enqueue(first.userId, initial), true);
  assert.equal(await service.enqueue(first.userId, initial), false, "a duplicate event must be ignored");
  await expectStatus(notifications, {}, 401);
  const firstPage = await expectJson(notifications, { token: first.token }, 200);
  assert.deepEqual(firstPage.items, [initial]);
  assert.ok(typeof firstPage.nextCursor === "string" && firstPage.nextCursor.length > 0);
  assert.deepEqual(await expectJson(notifications, { token: second.token }, 200), {
    items: [], nextCursor: null,
  });

  const newerVersion = { ...initial, version: 2, title: "Revised notice" };
  const delayed = fixtureNotification("late-arrival", 1, "2027-01-01T00:00:00.000Z");
  assert.equal(await service.enqueue(first.userId, newerVersion), true);
  assert.equal(await service.enqueue(first.userId, initial), false, "an older version must be ignored");
  assert.equal(await service.enqueue(first.userId, delayed), true);
  const pageUrl = new URL(notifications);
  pageUrl.searchParams.set("cursor", firstPage.nextCursor);
  const continued = await expectJson(pageUrl, { token: first.token }, 200);
  assert.deepEqual(continued.items, [newerVersion, delayed]);
  assert.notEqual(continued.nextCursor, firstPage.nextCursor);
  pageUrl.searchParams.set("cursor", continued.nextCursor);
  assert.deepEqual(await expectJson(pageUrl, { token: first.token }, 200), {
    items: [], nextCursor: null,
  });

  const receipt = `${notifications}/${encodeURIComponent(eventId)}/receipts`;
  const opened = { status: "opened", receivedAt: "2027-01-02T02:00:00.000Z" };
  const listed = { status: "listed", receivedAt: "2027-01-02T01:00:00.000Z" };
  await expectStatus(receipt, { method: "POST", token: second.token, body: listed }, 404);
  await expectStatus(receipt, { method: "POST", token: first.token, body: listed }, 204);
  await expectStatus(receipt, { method: "POST", token: first.token, body: opened }, 204);
  await expectStatus(receipt, { method: "POST", token: first.token, body: listed }, 204);
  const receiptDoc = (user) => notificationState(db, user, "notificationReceipts", keyFor(eventId));
  assert.deepEqual((await receiptDoc(first).get()).data(), opened);
  assert.equal((await receiptDoc(second).get()).exists, false);

  const deviceId = "shared-device-id";
  const devicePath = `${api}/devices/${encodeURIComponent(deviceId)}/fcm-token`;
  const deviceDoc = (user) => notificationState(db, user, "notificationDevices", keyFor(deviceId));
  const firstDevice = { token: "fixture-fcm-registration-first" };
  const secondDevice = { token: "fixture-fcm-registration-second" };
  await expectStatus(devicePath, { method: "PUT", token: first.token, body: firstDevice }, 204);
  await expectStatus(devicePath, { method: "PUT", token: second.token, body: secondDevice }, 204);
  assert.ok((await deviceDoc(first).get()).get("token") === firstDevice.token, "first registration persisted");
  assert.ok((await deviceDoc(second).get()).get("token") === secondDevice.token, "second registration persisted");
  await expectStatus(devicePath, { method: "DELETE", token: second.token }, 204);
  assert.equal((await deviceDoc(second).get()).exists, false);
  assert.ok((await deviceDoc(first).get()).get("token") === firstDevice.token, "other registration was retained");

  const firstPrefs = { enabledKinds: ["notice", "deadline"] };
  const secondPrefs = { enabledKinds: [] };
  await expectStatus(preferences, { method: "PUT", token: first.token, body: firstPrefs }, 204);
  await expectStatus(preferences, { method: "PUT", token: second.token, body: secondPrefs }, 204);
  await expectStatus(preferences, {
    method: "PUT", token: first.token, body: { enabledKinds: ["invalid"] },
  }, 400);
  const prefsDoc = (user) => notificationState(db, user, "notificationState", "preferences");
  assert.deepEqual((await prefsDoc(first).get()).data(), firstPrefs);
  assert.deepEqual((await prefsDoc(second).get()).data(), secondPrefs);
}

test("app-session calendar and notification APIs verify data isolation",
  { timeout: 120_000 }, async (t) => {
    assert.equal(process.env.FIRESTORE_EMULATOR_HOST, "127.0.0.1:8081",
      "this test requires the loopback Firestore emulator");
    const admin = initializeApp({ projectId: project }, "inbbi-domain-test");
    t.after(() => deleteApp(admin));
    const db = getFirestore(admin);
    const sessionUrl = await startSessionFixture(t);
    const first = await login(sessionUrl, "fixture-student-a");
    const second = await login(sessionUrl, "fixture-student-b");
    assert.notEqual(first.userId, second.userId);

    await t.test("calendar overlap, Seoul date-only and user-scoped CRUD", () => verifyCalendar(first, second));
    await t.test("Flutter single-origin base URL proxies calendar preflight, writes and reads", () =>
      verifyCalendarProxy(sessionUrl, first));
    await t.test("notification cursor, receipts, registrations and preferences", () =>
      verifyNotifications(db, first, second));
    await t.test("closing an app session denies domain access", async () => {
      await expectStatus(new URL("logout", sessionUrl), {
        method: "POST", body: { refreshToken: first.refreshToken },
      }, 204);
      await expectStatus(january, { token: first.token }, 401);
      await expectStatus(notifications, { token: first.token }, 401);
      await expectStatus(preferences, {
        method: "PUT", token: first.token, body: { enabledKinds: [] },
      }, 401);
      await expectStatus(january, { token: second.token }, 200);
      await expectStatus(notifications, { token: second.token }, 200);
    });
  });
