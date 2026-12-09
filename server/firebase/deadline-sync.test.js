const assert = require("node:assert/strict");
const { test } = require("node:test");
const { createDeadlineSync } = require("./deadline-sync");

const USER = "a".repeat(64);
const OTHER = "b".repeat(64);
const NOW = Date.parse("2026-12-09T00:00:00Z");
const AUTHORIZATION = "Bearer synthetic_session";
const request = { body: {}, get: (key) => key === "Authorization" ? AUTHORIZATION : undefined };
const item = {
  id: "assignment:4:7", courseId: "4", sourceId: "7", kind: "assignment",
  title: "Example assignment", url: "https://learn.inha.ac.kr/mod/assign/view.php?id=7",
  dueAt: "2026-12-12T01:00:00Z",
};

function store() {
  const records = new Map();
  const doc = (path) => ({
    path, id: path.split("/").at(-1),
    collection: (name) => collection(`${path}/${name}`),
  });
  const collection = (path, filters = [], maximum = Infinity) => ({
    path, filters, maximum,
    doc: (name) => doc(`${path}/${name}`),
    where: (field, operator, value) => {
      assert.equal(operator, "==");
      return collection(path, [...filters, [field, value]], maximum);
    },
    limit: (count) => collection(path, filters, count),
  });
  const snapshot = (ref, data) => ({
    ref, id: ref.id, exists: data !== undefined,
    data: () => data, get: (key) => data?.[key],
  });
  function entries(path) {
    return [...records].filter(([key]) =>
      key.startsWith(`${path}/`) && !key.slice(path.length + 1).includes("/"));
  }
  const firestore = () => ({
    collection,
    async runTransaction(run) {
      const changes = [];
      const read = async (ref) => {
        assert.equal(changes.length, 0, "Firestore requires reads before writes");
        if (ref.filters) {
          const docs = entries(ref.path)
            .filter(([, data]) => ref.filters.every(([key, value]) => data[key] === value))
            .slice(0, ref.maximum).map(([path, data]) => snapshot(doc(path), data));
          return { docs, empty: !docs.length, size: docs.length };
        }
        return snapshot(ref, records.get(ref.path));
      };
      const result = await run({
        get: read,
        getAll: async (...refs) => Promise.all(refs.map(read)),
        set: (ref, data) => changes.push(() => records.set(ref.path, structuredClone(data))),
        delete: (ref) => changes.push(() => records.delete(ref.path)),
      });
      for (const change of changes) change();
      return result;
    },
  });
  return { firestore, records, entries: (uid, name) => entries(`users/${uid}/${name}`) };
}

function fixture() {
  const db = store();
  let source = { status: "ready", collectedAt: "2026-12-09T00:00:00Z", items: [item] };
  const sync = createDeadlineSync(db.firestore, async (authorization) => {
    assert.equal(authorization, AUTHORIZATION);
    return source;
  }, { clock: () => NOW });
  return { ...db, sync, setSource: (value) => { source = { ...source, ...value }; } };
}

test("an authoritative source creates one stable event and reschedules its reminder", async () => {
  const db = fixture();
  const run = () => db.sync(request, USER);
  assert.equal((await run()).status, 200);
  const firstEvents = db.entries(USER, "appEvents");
  const firstReminders = db.entries(USER, "deadlineReminders");
  assert.equal(firstEvents.length, 1);
  assert.equal(firstReminders.length, 1);
  assert.match(firstEvents[0][0], /\/iclass-[a-f0-9]{64}$/);
  assert.equal(Date.parse(firstEvents[0][1].start), Date.parse(item.dueAt));
  assert.equal(Date.parse(firstReminders[0][1].scheduledAt), Date.parse("2026-12-11T01:00:00Z"));
  await run();
  assert.deepEqual(db.entries(USER, "appEvents"), firstEvents);
  assert.deepEqual(db.entries(USER, "deadlineReminders"), firstReminders);
  db.setSource({
    collectedAt: "2026-12-09T00:01:00Z",
    items: [{ ...item, dueAt: "2026-12-13T07:00:00Z" }],
  });
  await run();
  const [event] = db.entries(USER, "appEvents");
  const [reminder] = db.entries(USER, "deadlineReminders");
  assert.equal(event[0], firstEvents[0][0]);
  assert.equal(reminder[0], firstReminders[0][0]);
  assert.equal(Date.parse(event[1].start), Date.parse("2026-12-13T07:00:00Z"));
  assert.equal(Date.parse(reminder[1].scheduledAt), Date.parse("2026-12-12T07:00:00Z"));
});

test("partial collections preserve existing records, then ready removes obsolete managed records", async () => {
  const db = fixture();
  await db.sync(request, USER);
  await db.sync(request, OTHER);
  const manualPath = `users/${USER}/appEvents/manual`;
  db.records.set(manualPath, { title: "Personal event" });
  const first = [...db.records];
  db.setSource({ status: "partial", items: [] });
  await db.sync(request, USER);
  assert.deepEqual([...db.records], first);
  db.setSource({ status: "ready", collectedAt: "2026-12-09T00:01:00Z" });
  await db.sync(request, USER);
  assert.deepEqual(db.entries(USER, "appEvents"), [[manualPath, { title: "Personal event" }]]);
  assert.deepEqual(db.entries(USER, "deadlineReminders"), []);
  assert.equal(db.entries(OTHER, "appEvents").length, 1);
  assert.equal(db.entries(OTHER, "deadlineReminders").length, 1);
});

test("an elapsed deadline has a calendar event and no pending reminder", async () => {
  const db = fixture();
  await db.sync(request, USER);
  db.setSource({
    collectedAt: "2026-12-09T00:01:00Z",
    items: [{ ...item, dueAt: "2026-12-08T01:00:00Z" }],
  });
  await db.sync(request, USER);
  assert.equal(db.entries(USER, "appEvents").length, 1);
  assert.deepEqual(db.entries(USER, "deadlineReminders"), []);
});

test("older ready and malformed snapshots cannot delete saved calendar items", async () => {
  const db = fixture();
  await db.sync(request, USER);
  const first = [...db.records];
  db.setSource({ collectedAt: "2026-12-08T23:59:00Z", items: [] });
  const outdated = await db.sync(request, USER);
  assert.equal(outdated.body.status, "stale");
  assert.deepEqual([...db.records], first);
  db.setSource({
    collectedAt: "2026-12-09T00:02:00Z",
    items: [{ ...item, dueAt: "2026-12-13T07:00:00" }],
  });
  await assert.rejects(db.sync(request, USER), { status: 502, code: "deadline_source_error" });
  assert.deepEqual([...db.records], first);
});
