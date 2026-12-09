const { FieldPath } = require("firebase-admin/firestore");
const { IdentityError } = require("./identity");

const EVENTS_PATH = "/api/v1/calendar/events";
const APP_EVENTS_PATH = "/api/v1/calendar/app-events";
const DAY_MS = 24 * 60 * 60 * 1000;
const PAGE_SIZE = 100;
const MAX_BODY_BYTES = 8192;
const TEXT_LIMITS = { title: 200, category: 64, location: 500, description: 4000 };
const REQUIRED_FIELDS = ["title", "category", "allDay", "start", "end"];
const EVENT_FIELDS = [...REQUIRED_FIELDS, "location", "description", "isCompleted"];
const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const ISO_TIMESTAMP = /^(\d{4}-\d{2}-\d{2})T((?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d)(?:\.(\d{1,6}))?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;
const SAFE_ID = /^(?!__.*__$)[A-Za-z0-9_-]{1,128}$/;
const seoulClock = new Intl.DateTimeFormat("en", {
  timeZone: "Asia/Seoul",
  timeZoneName: "longOffset",
});

function invalidInput() {
  return new IdentityError(400, "invalid_input");
}

function dateOnly(value) {
  if (typeof value !== "string" || !DATE_ONLY.test(value)) {
    throw invalidInput();
  }
  const date = new Date(`${value}T00:00:00Z`);
  if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== value) {
    throw invalidInput();
  }
  return date.getTime();
}

// Fixed-width UTC strings sort chronologically and retain Dart's microseconds.
function utcKey(milliseconds, fraction = "000000") {
  const iso = new Date(milliseconds).toISOString();
  if (!DATE_ONLY.test(iso.slice(0, 10))) {
    throw invalidInput();
  }
  return `${iso.slice(0, 20)}${fraction}Z`;
}

function timestamp(value) {
  const match = typeof value === "string" && ISO_TIMESTAMP.exec(value);
  if (!match) {
    throw invalidInput();
  }
  const [, date, time, fraction = "", offset] = match;
  dateOnly(date);
  const milliseconds = Date.parse(`${date}T${time}${offset}`);
  const microseconds = fraction.padEnd(6, "0");
  return { key: utcKey(milliseconds, microseconds), milliseconds, microseconds };
}

function seoulOffset(milliseconds) {
  const zone = seoulClock.formatToParts(milliseconds)
    .find((part) => part.type === "timeZoneName").value;
  const [, sign, hours, minutes, seconds = "0"] = /^GMT([+-])(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(zone);
  const offset = ((Number(hours) * 60 + Number(minutes)) * 60 + Number(seconds)) * 1000;
  return sign === "+" ? offset : -offset;
}

function seoulMidnight(value) {
  const midnight = dateOnly(value);
  const beforeOffset = seoulOffset(midnight - DAY_MS);
  const afterOffset = seoulOffset(midnight + DAY_MS);
  const before = midnight - beforeOffset;
  const after = midnight - afterOffset;
  // A repeated midnight uses its earlier occurrence. A skipped one moves forward by the gap.
  if (beforeOffset === afterOffset || seoulOffset(before) === beforeOffset) {
    return utcKey(before);
  }
  return utcKey(seoulOffset(after) === afterOffset ? after : before);
}

function draftBody(request, creating) {
  const { body, rawBody } = request;
  if (!body || typeof body !== "object" || Array.isArray(body)
      || (rawBody?.length ?? 0) > MAX_BODY_BYTES) {
    throw invalidInput();
  }
  const keys = Object.keys(body);
  if (!keys.length || keys.some((key) => !EVENT_FIELDS.includes(key))
      || (creating && REQUIRED_FIELDS.some((key) => !Object.hasOwn(body, key)))) {
    throw invalidInput();
  }
  return body;
}

function normalizeEvent(event) {
  for (const [key, limit] of Object.entries(TEXT_LIMITS)) {
    const value = event[key];
    if (typeof value !== "string" || value.length > limit
        || ((key === "title" || key === "category") && !value.trim())) {
      throw invalidInput();
    }
  }
  if (typeof event.allDay !== "boolean" || typeof event.isCompleted !== "boolean") {
    throw invalidInput();
  }
  const { allDay, start, end } = event;
  const startUtc = allDay ? seoulMidnight(start) : timestamp(start).key;
  const endUtc = allDay ? seoulMidnight(end) : timestamp(end).key;
  if (startUtc >= endUtc) {
    throw invalidInput();
  }
  return {
    title: event.title.trim(),
    category: event.category,
    allDay,
    start: allDay ? start : startUtc.replace(/(\.\d{3})000Z$/, "$1Z"),
    end: allDay ? end : endUtc.replace(/(\.\d{3})000Z$/, "$1Z"),
    location: event.location,
    description: event.description,
    isCompleted: event.isCompleted,
    startUtc,
    endUtc,
  };
}

function publicEvent(id, data) {
  const fields = EVENT_FIELDS.map((key) => [key, data[key]]);
  return { id, ...Object.fromEntries(fields) };
}

function decodeCursor(cursor, uid, min, max) {
  if (typeof cursor !== "string" || cursor.length > 512 || !/^[A-Za-z0-9_-]+$/.test(cursor)) {
    throw invalidInput();
  }
  let decoded;
  try {
    decoded = JSON.parse(Buffer.from(cursor, "base64url").toString("utf8"));
  } catch {
    throw invalidInput();
  }
  if (!Array.isArray(decoded) || decoded.length !== 6) {
    throw invalidInput();
  }
  const [cursorUid, cursorMin, cursorMax, end, start, id] = decoded;
  if (cursorUid !== uid || cursorMin !== min || cursorMax !== max
      || typeof id !== "string" || !SAFE_ID.test(id)
      || timestamp(end).key !== end || timestamp(start).key !== start
      || end <= min || start >= max || start >= end) {
    throw invalidInput();
  }
  return { end, start, id };
}

async function listEvents(events, uid, { timeMin, timeMax, cursor }) {
  const rangeStart = timestamp(timeMin);
  const rangeEnd = timestamp(timeMax);
  const min = rangeStart.key;
  const max = rangeEnd.key;
  const length = rangeEnd.milliseconds - rangeStart.milliseconds;
  if (min >= max || length > 62 * DAY_MS
      || (length === 62 * DAY_MS && rangeEnd.microseconds > rangeStart.microseconds)) {
    throw invalidInput();
  }
  let query = events
    .where("endUtc", ">", min).where("startUtc", "<", max)
    .orderBy("endUtc").orderBy("startUtc").orderBy(FieldPath.documentId());
  if (cursor !== undefined) {
    const position = decodeCursor(cursor, uid, min, max);
    query = query.startAfter(position.end, position.start, events.doc(position.id));
  }
  const { docs } = await query.limit(PAGE_SIZE + 1).get();
  const page = docs.slice(0, PAGE_SIZE);
  const last = page.at(-1);
  const nextCursor = docs.length > PAGE_SIZE
    ? Buffer.from(JSON.stringify([uid, min, max, last.get("endUtc"), last.get("startUtc"), last.id]))
      .toString("base64url")
    : null;
  return { items: page.map((doc) => publicEvent(doc.id, doc.data())), nextCursor };
}

function eventId(path) {
  let id;
  try {
    id = decodeURIComponent(path.slice(APP_EVENTS_PATH.length + 1));
  } catch {
    throw invalidInput();
  }
  if (!SAFE_ID.test(id)) {
    throw invalidInput();
  }
  return id;
}

function createCalendar(firestore) {
  return async (request, uid) => {
    if (typeof uid !== "string" || !/^[a-f0-9]{64}$/.test(uid)) {
      throw new IdentityError(401, "invalid_credentials");
    }
    const db = firestore();
    const events = db.collection("users").doc(uid).collection("appEvents");
    if (request.path === EVENTS_PATH && request.method === "GET") {
      return { status: 200, body: await listEvents(events, uid, request.query) };
    }
    if (request.path === APP_EVENTS_PATH && request.method === "POST") {
      const draft = draftBody(request, true);
      const data = normalizeEvent({ location: "", description: "", isCompleted: false, ...draft });
      const doc = events.doc();
      await doc.create(data);
      return { status: 201, body: publicEvent(doc.id, data) };
    }
    if (!request.path.startsWith(`${APP_EVENTS_PATH}/`)
        || !["PATCH", "DELETE"].includes(request.method)) {
      throw new IdentityError(404, "not_found");
    }
    const id = eventId(request.path);
    if (id.startsWith("iclass-")) {
      throw new IdentityError(403, "forbidden");
    }
    const doc = events.doc(id);
    const draft = request.method === "PATCH" ? draftBody(request, false) : null;
    return db.runTransaction(async (transaction) => {
      const snapshot = await transaction.get(doc);
      if (!snapshot.exists) {
        throw new IdentityError(404, "event_not_found");
      }
      if (draft === null) {
        transaction.delete(doc);
        return { status: 204 };
      }
      const data = normalizeEvent({ ...snapshot.data(), ...draft });
      transaction.set(doc, data);
      return { status: 200, body: publicEvent(id, data) };
    });
  };
}

module.exports = { createCalendar, normalizeEvent };
