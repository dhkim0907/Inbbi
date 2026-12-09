const { createHash } = require("node:crypto");
const { normalizeEvent } = require("./calendar");
const { IdentityError } = require("./identity");

const SOURCE = "iclass-deadline";
const LEAD_TIME_MS = 24 * 60 * 60 * 1000;
const MAX_TRANSACTION_WRITES = 500;
const SOURCE_STATUSES = new Set(["ready", "partial", "stale", "unavailable", "not_collected"]);
const CATEGORY = new Map([["assignment", "과제"], ["lecture", "강의"], ["quiz", "퀴즈"]]);
const ACTIVITY_ID = /^[1-9][0-9]{0,17}$/;
const ACTIVITY_LINK = /^https:\/\/learn\.inha\.ac\.kr\/mod\/([a-z]+)\/view\.php\?id=([1-9][0-9]{0,17})$/;
const UTC_TIMESTAMP = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/;

function sourceError() {
  return new IdentityError(502, "deadline_source_error");
}

function instant(value) {
  if (typeof value !== "string" || !UTC_TIMESTAMP.test(value)) {
    throw sourceError();
  }
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds)
      || new Date(milliseconds).toISOString().slice(0, 19) !== value.slice(0, 19)) {
    throw sourceError();
  }
  return milliseconds;
}

function project(item, now) {
  const sourceId = item?.sourceId;
  const courseId = item?.courseId;
  const category = CATEGORY.get(item?.kind);
  const source = item?.kind === "assignment" ? "assignment" : "learning";
  const link = typeof item?.url === "string" ? ACTIVITY_LINK.exec(item.url) : null;
  if (typeof sourceId !== "string" || !ACTIVITY_ID.test(sourceId)
      || typeof courseId !== "string" || !ACTIVITY_ID.test(courseId)
      || !category || item.id !== `${source}:${courseId}:${sourceId}`
      || typeof item.title !== "string" || !item.title.trim()
      || link?.[2] !== sourceId
      || (item.kind === "assignment" && link[1] !== "assign")) {
    throw sourceError();
  }
  const due = instant(item.dueAt);
  const id = "iclass-" + createHash("sha256").update(item.id).digest("hex");
  const title = item.title.trim().slice(0, 200);
  const origin = { source: SOURCE, deadlineId: item.id };
  const event = {
    ...normalizeEvent({
      title, category, allDay: false, isCompleted: false, location: "", description: item.url,
      start: item.dueAt, end: new Date(due + 60_000).toISOString(),
    }),
    ...origin,
  };
  const reminder = due > now ? {
    ...origin,
    courseId,
    title,
    kind: item.kind,
    dueAt: item.dueAt,
    scheduledAt: new Date(due - LEAD_TIME_MS).toISOString(),
  } : null;
  return { id, event, reminder };
}

function changes(collection, current, desired, { preserveProcessed = false } = {}) {
  const existing = new Map(current.docs.map((document) => [document.id, document]));
  const upserts = [];
  for (const [id, data] of desired) {
    const previous = existing.get(id)?.data();
    if (preserveProcessed && previous?.processedAt && previous.dueAt === data.dueAt) {
      continue;
    }
    if (!previous || Object.entries(data).some(([field, value]) => previous[field] !== value)) {
      upserts.push([collection.doc(id), data]);
    }
  }
  const deletes = current.docs.filter((document) => !desired.has(document.id));
  return { upserts, deletes };
}

function createDeadlineSync(firestore, readDeadlines, { clock = Date.now } = {}) {
  return async (request, uid) => {
    if (typeof uid !== "string" || !/^[a-f0-9]{64}$/.test(uid)) {
      throw new IdentityError(401, "invalid_credentials");
    }
    if (!request.body || typeof request.body !== "object" || Array.isArray(request.body)
        || Object.keys(request.body).length !== 0) {
      throw new IdentityError(400, "invalid_input");
    }
    const db = firestore();
    const user = db.collection("users").doc(uid);
    const state = user.collection("syncState").doc("courseDeadlines");
    const events = user.collection("appEvents");
    const reminders = user.collection("deadlineReminders");
    return db.runTransaction(async (transaction) => {
      const previous = await transaction.get(state);
      // Fetch under the same per-user transaction so an earlier request cannot
      // publish over a newer result after waiting on the Firestore lock.
      const source = await readDeadlines(request.get("Authorization"));
      if (!SOURCE_STATUSES.has(source?.status)) {
        throw sourceError();
      }
      const body = {
        status: source.status,
        collectedAt: source.collectedAt,
        eventsUpserted: 0,
        eventsDeleted: 0,
        remindersUpserted: 0,
        remindersCancelled: 0,
      };
      if (source.status !== "ready") {
        return { status: 200, body };
      }
      const collected = instant(source.collectedAt);
      const previousCollected = previous.data()?.collectedAt;
      if (previousCollected && collected < instant(previousCollected)) {
        return { status: 200, body: { ...body, status: "stale" } };
      }
      if (!Array.isArray(source.items)) {
        throw sourceError();
      }
      const nextEvents = new Map();
      const nextReminders = new Map();
      const now = clock();
      for (const item of source.items) {
        const { id, event, reminder } = project(item, now);
        if (nextEvents.has(id)) {
          throw sourceError();
        }
        nextEvents.set(id, event);
        if (reminder) {
          nextReminders.set(id, reminder);
        }
      }

      const currentEvents = await transaction.get(events.where("source", "==", SOURCE));
      const currentReminders = await transaction.get(reminders.where("source", "==", SOURCE));
      const eventChanges = changes(events, currentEvents, nextEvents);
      const reminderChanges = changes(reminders, currentReminders, nextReminders, { preserveProcessed: true });
      const writeState = source.collectedAt !== previousCollected;
      const writes = [eventChanges, reminderChanges].reduce(
        (count, { upserts, deletes }) => count + upserts.length + deletes.length,
        Number(writeState),
      );
      if (writes > MAX_TRANSACTION_WRITES) {
        throw new IdentityError(503, "deadline_sync_limit");
      }

      for (const { upserts, deletes } of [eventChanges, reminderChanges]) {
        for (const [document, data] of upserts) {
          transaction.set(document, data);
        }
        for (const document of deletes) {
          transaction.delete(document.ref);
        }
      }
      if (writeState) {
        transaction.set(state, { collectedAt: source.collectedAt });
      }
      return {
        status: 200,
        body: {
          ...body,
          eventsUpserted: eventChanges.upserts.length,
          eventsDeleted: eventChanges.deletes.length,
          remindersUpserted: reminderChanges.upserts.length,
          remindersCancelled: reminderChanges.deletes.length,
        },
      };
    });
  };
}

module.exports = { createDeadlineSync };
