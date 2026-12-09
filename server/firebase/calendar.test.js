const assert = require("node:assert/strict");
const { test } = require("node:test");
const { createCalendar } = require("./calendar");

const UID = "a".repeat(64);
const APP_EVENTS_PATH = "/api/v1/calendar/app-events";

function fixture() {
  const writes = [];
  const events = {
    doc() {
      return { id: "fixture-event", create: (data) => writes.push(data) };
    },
  };
  const handler = createCalendar(() => ({
    collection(name) {
      assert.equal(name, "users");
      return {
        doc(id) {
          assert.equal(id, UID);
          return {
            collection(subcollection) {
              assert.equal(subcollection, "appEvents");
              return events;
            },
          };
        },
      };
    },
  }));

  return {
    writes,
    create: (body) => handler({ method: "POST", path: APP_EVENTS_PATH, body }, UID),
    deleteSynced: () => handler({ method: "DELETE", path: `${APP_EVENTS_PATH}/iclass-example` }, UID),
  };
}

test("an offset event retains microseconds when normalized to UTC", async () => {
  const { create, writes } = fixture();
  const { status, body } = await create({
    title: "강의",
    category: "일정",
    allDay: false,
    start: "2026-12-08T09:00:00.123456+09:00",
    end: "2026-12-08T09:00:00.123457+09:00",
  });
  assert.equal(status, 201);
  assert.equal(body.start, "2026-12-08T00:00:00.123456Z");
  assert.equal(body.end, "2026-12-08T00:00:00.123457Z");
  assert.equal(writes[0].startUtc, body.start);
  assert.equal(writes[0].endUtc, body.end);
  assert.equal(Object.hasOwn(body, "startUtc"), false);
});

test("synced deadlines cannot be deleted through the manual event route", async () => {
  const { deleteSynced, writes } = fixture();
  await assert.rejects(deleteSynced(), { status: 403, code: "forbidden" });
  assert.equal(writes.length, 0);
});

test("exclusive all-day dates remain unchanged across a Seoul month boundary", async () => {
  const { create, writes } = fixture();
  const { body } = await create({
    title: "종일 일정",
    category: "일정",
    allDay: true,
    start: "2026-12-31",
    end: "2027-01-01",
  });
  assert.equal(body.start, "2026-12-31");
  assert.equal(body.end, "2027-01-01");
  assert.equal(writes[0].startUtc, "2026-12-30T15:00:00.000000Z");
  assert.equal(writes[0].endUtc, "2026-12-31T15:00:00.000000Z");
});

test("invalid leap dates, offsets and intervals are rejected before writes", async () => {
  const { create, writes } = fixture();
  const required = { title: "일정", category: "일정", allDay: false };
  for (const invalid of [
    { start: "2026-02-29T00:00:00Z", end: "2026-03-02T00:00:00Z" },
    { start: "2026-12-08T00:00:00", end: "2026-12-09T00:00:00Z" },
    { start: "2026-12-08T09:00:00+09:00", end: "2026-12-08T00:00:00Z" },
  ]) {
    await assert.rejects(create({ ...required, ...invalid }), { status: 400, code: "invalid_input" });
  }
  assert.equal(writes.length, 0);
});
