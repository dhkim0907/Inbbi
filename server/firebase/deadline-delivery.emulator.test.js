const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const { test } = require("node:test");
const { deleteApp, initializeApp } = require("firebase-admin/app");
const { getFirestore } = require("firebase-admin/firestore");
const { createDeadlineSync } = require("./deadline-sync");
const { createDeadlineDelivery } = require("./deadline-delivery");

const projectId = "demo-inbbi";

test("Firestore sync, delivery, reschedule, and cancellation use one user's records", {
  timeout: 60_000,
}, async (t) => {
  assert.match(process.env.FIRESTORE_EMULATOR_HOST ?? "", /^(127\.0\.0\.1|localhost):\d+$/,
    "a loopback Firestore emulator is required");
  const uid = randomBytes(32).toString("hex");
  const app = initializeApp({ projectId }, `deadline-emulator-${uid}`);
  const db = getFirestore(app);
  const user = db.collection("users").doc(uid);
  t.after(async () => {
    try {
      await db.recursiveDelete(user);
    } finally {
      await deleteApp(app);
    }
  });

  const events = user.collection("appEvents");
  const reminders = user.collection("deadlineReminders");
  const notifications = user.collection("notifications");
  const request = { body: {}, get: () => "Bearer emulator-fixture" };
  const due = "2026-12-11T00:00:00Z";
  const assignment = {
    id: "assignment:19:23", courseId: "19", sourceId: "23", kind: "assignment",
    title: "Emulator deadline", url: "https://learn.inha.ac.kr/mod/assign/view.php?id=23", dueAt: due,
  };
  let source = { status: "ready", collectedAt: "2026-12-09T00:00:00Z", items: [assignment] };
  let now = Date.parse("2026-12-10T00:01:00Z");
  const options = { clock: () => now };
  const sync = createDeadlineSync(() => db, async () => source, options);
  const deliver = createDeadlineDelivery(() => db, null, options);

  await sync(request, uid);
  const firstEvents = await events.get();
  assert.equal(firstEvents.size, 1);
  const id = firstEvents.docs[0].id;
  assert.equal((await reminders.doc(id).get()).get("scheduledAt"), "2026-12-10T00:00:00.000Z");

  await deliver();
  const claimed = await reminders.doc(id).get();
  assert.equal(claimed.get("scheduledAt"), undefined);
  assert.ok(claimed.get("processedAt"));
  const firstFeed = await notifications.get();
  assert.equal(firstFeed.size, 1);
  assert.equal(firstFeed.docs[0].get("event").title, assignment.title);

  await sync(request, uid);
  await deliver();
  assert.equal((await reminders.doc(id).get()).get("scheduledAt"), undefined);
  assert.equal((await notifications.get()).size, 1);

  source = {
    ...source, collectedAt: "2026-12-10T00:01:01Z",
    items: [{ ...assignment, dueAt: "2026-12-12T00:00:00Z" }],
  };
  await sync(request, uid);
  assert.equal((await events.get()).docs[0].id, id);
  assert.equal((await reminders.doc(id).get()).get("scheduledAt"), "2026-12-11T00:00:00.000Z");

  source = { ...source, collectedAt: "2026-12-10T00:01:02Z", items: [] };
  await sync(request, uid);
  now = Date.parse("2026-12-11T00:02:00Z");
  await deliver();
  assert.equal((await reminders.get()).empty, true);
  assert.equal((await events.get()).empty, true);
  assert.equal((await notifications.get()).size, 1);
});
