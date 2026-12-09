const assert = require("node:assert/strict");
const { test } = require("node:test");
const { createDeadlineDelivery } = require("./deadline-delivery");

const USER = "a".repeat(64);
const OTHER = "b".repeat(64);
const NOW = Date.parse("2026-12-09T10:00:00Z");
const DUE = "2026-12-10T09:00:00.000Z";
const SCHEDULED = "2026-12-09T09:00:00.000Z";
const reminderId = (key) => "iclass-" + Buffer.from(key).toString("hex").padEnd(64, "0");

function fixture({ failPush = false, useMessaging = true, afterDueQuery } = {}) {
  const records = new Map();
  const messages = [];
  const doc = (path) => ({
    path,
    id: path.split("/").at(-1),
    get parent() { return collection(path.split("/").slice(0, -1).join("/")); },
    collection: (name) => collection(`${path}/${name}`),
    get: async () => snapshot(path),
  });
  const snapshot = (path, value = records.get(path)) => ({
    ref: doc(path),
    id: path.split("/").at(-1),
    exists: value !== undefined,
    data: () => value === undefined ? undefined : structuredClone(value),
    get: (field) => value?.[field],
  });
  const collection = (path, { group = false, filters = [], order, maximum = Infinity } = {}) => {
    const options = { group, filters, order, maximum };
    return {
      path,
      id: path.split("/").at(-1),
      get parent() { return path.includes("/") ? doc(path.split("/").slice(0, -1).join("/")) : null; },
      doc: (id) => doc(`${path}/${id}`),
      where: (field, operator, value) => collection(path, {
        ...options, filters: [...filters, { field, operator, value }],
      }),
      orderBy: (field) => collection(path, { ...options, order: field }),
      limit: (count) => collection(path, { ...options, maximum: count }),
      async get() {
        let rows = [...records].filter(([key, data]) => {
          const collectionPath = key.split("/").slice(0, -1).join("/");
          if ((group ? collectionPath.split("/").at(-1) : collectionPath) !== path) return false;
          return filters.every(({ field, operator, value }) => {
            if (operator === "<=") return data[field] !== undefined && data[field] <= value;
            assert.equal(operator, "==");
            return data[field] === value;
          });
        });
        if (order) rows.sort(([, a], [, b]) => String(a[order]).localeCompare(String(b[order])));
        const docs = rows.slice(0, maximum).map(([key, value]) => snapshot(key, value));
        if (group) afterDueQuery?.(records);
        return { docs, size: docs.length, empty: !docs.length };
      },
    };
  };
  let transactionTail = Promise.resolve();
  const db = {
    collection,
    collectionGroup: (name) => collection(name, { group: true }),
    runTransaction(callback) {
      const transaction = transactionTail.then(async () => {
        const writes = [];
        const get = async (ref) => {
          assert.equal(writes.length, 0, "Firestore requires every read before writes");
          return ref.get();
        };
        const result = await callback({
          get,
          getAll: (...refs) => Promise.all(refs.map(get)),
          set: (ref, value) => writes.push(() => records.set(ref.path, structuredClone(value))),
          delete: (ref) => writes.push(() => records.delete(ref.path)),
        });
        for (const write of writes) write();
        return result;
      });
      transactionTail = transaction.catch(() => {});
      return transaction;
    },
  };
  const messaging = () => ({
    async sendEachForMulticast(message) {
      messages.push(message);
      if (failPush) throw Error("synthetic FCM failure");
      return {
        successCount: message.tokens.length, failureCount: 0,
        responses: message.tokens.map(() => ({ success: true })),
      };
    },
  });
  const run = createDeadlineDelivery(() => db, useMessaging ? messaging : null, { clock: () => NOW });
  const entries = (uid, name) => [...records]
    .filter(([path]) => path.startsWith(`users/${uid}/${name}/`)).map(([, value]) => value);
  const seedReminder = (uid, id, values = {}) => {
    const path = `users/${uid}/deadlineReminders/${reminderId(id)}`;
    records.set(path, {
      source: "iclass-deadline", deadlineId: "assignment:1:7", courseId: "1",
      kind: "assignment", title: "Example assignment", dueAt: DUE,
      scheduledAt: SCHEDULED, ...values,
    });
    return path;
  };
  return { records, messages, run, entries, seedReminder };
}

test("due reminders are claimed once and sent only to the owning user's devices", async () => {
  const db = fixture();
  db.seedReminder(USER, "reminder");
  db.records.set(`users/${USER}/notificationDevices/a`, { token: "owner-device" });
  db.records.set(`users/${OTHER}/notificationDevices/b`, { token: "other-device" });
  await Promise.all([db.run(), db.run()]);
  assert.equal(db.entries(USER, "notifications").length, 1);
  assert.equal(db.entries(OTHER, "notifications").length, 0);
  assert.equal(db.messages.length, 1);
  assert.deepEqual(db.messages[0].tokens, ["owner-device"]);
  assert.equal(db.messages[0].data.title, "I-Class 마감 알림");
  assert.equal(db.messages[0].notification.title, db.messages[0].data.title);
  assert.equal(db.entries(USER, "deadlineReminders")[0].scheduledAt, undefined);
});

test("future, expired, disabled and cancelled reminders yield no notification", async () => {
  const db = fixture();
  db.seedReminder(USER, "future", { scheduledAt: "2026-12-09T11:00:00.000Z" });
  db.seedReminder(USER, "expired", { dueAt: "2026-12-09T09:30:00.000Z" });
  db.records.delete(db.seedReminder(USER, "cancelled"));
  db.seedReminder(OTHER, "disabled");
  db.records.set(`users/${OTHER}/notificationState/preferences`, { enabledKinds: ["course"] });
  await db.run();
  assert.equal(db.entries(USER, "notifications").length, 0);
  assert.equal(db.entries(OTHER, "notifications").length, 0);
  assert.equal(db.messages.length, 0);
  assert.equal(db.records.get(`users/${USER}/deadlineReminders/${reminderId("future")}`).scheduledAt,
    "2026-12-09T11:00:00.000Z");
});

test("the in-app notification remains available after an FCM failure", async () => {
  const db = fixture({ failPush: true });
  db.seedReminder(USER, "reminder");
  db.records.set(`users/${USER}/notificationDevices/a`, { token: "owner-device" });
  await db.run();
  await db.run();
  const [notification] = db.entries(USER, "notifications");
  assert.equal(notification.sequence, 1);
  assert.equal(notification.event.title, "Example assignment");
  assert.equal(db.messages.length, 1);
});

test("delivery without a messaging adapter still records the in-app event", async () => {
  const db = fixture({ useMessaging: false });
  db.seedReminder(USER, "reminder");
  await db.run();
  assert.equal(db.entries(USER, "notifications").length, 1);
  assert.equal(db.messages.length, 0);
});

test("the claim rechecks a reminder cancelled after the due query", async () => {
  let path;
  const db = fixture({ afterDueQuery: (records) => records.delete(path) });
  path = db.seedReminder(USER, "reminder");
  db.records.set(`users/${USER}/notificationDevices/a`, { token: "owner-device" });
  await db.run();
  assert.equal(db.entries(USER, "notifications").length, 0);
  assert.equal(db.messages.length, 0);
});
